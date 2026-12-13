"""Runs one chat turn (or a HITL resume) and yields typed events for SSE (ARCHITECTURE §12).

Also owns the semantic cache policy: only the first turn of a thread (so the question is
standalone), and only answers that were grounded, unblocked, completed and proposed nothing.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast

import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, StreamMode

from app.agents.deps import AgentDeps
from app.agents.graph import Graph
from app.agents.nodes import DecisionError, stream_text
from app.agents.state import FinPilotState
from app.llm.semantic_cache import SemanticCache
from app.observability.metrics import AGENT_REQUESTS
from app.repositories.threads import ThreadRepository
from app.repositories.users import UserRepository

log = structlog.get_logger(__name__)
CACHE_TASK = "chat"


@dataclass
class AgentEvent:
    event: str
    data: dict[str, Any]

    def sse(self) -> str:
        payload = json.dumps(self.data, default=str, ensure_ascii=False)
        return f"event: {self.event}\ndata: {payload}\n\n"


class _Collector:
    """Buffers custom events emitted by a cache replay (outside the graph)."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)


STREAM_MODES: list[StreamMode] = ["custom", "updates"]


def _config(thread_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}


class ChatRunner:
    def __init__(self, graph: Graph, cache: SemanticCache | None = None) -> None:
        self.graph = graph
        self.cache = cache

    async def pending_interrupt(self, thread_id: str) -> dict[str, Any] | None:
        snapshot = await self.graph.aget_state(_config(thread_id))
        for item in snapshot.interrupts:
            if isinstance(item.value, dict):
                return item.value
        return None

    async def state(self, thread_id: str) -> FinPilotState:
        snapshot = await self.graph.aget_state(_config(thread_id))
        return cast(FinPilotState, snapshot.values or {})

    async def turn(self, deps: AgentDeps, question: str) -> AsyncIterator[AgentEvent]:
        start = time.perf_counter()
        config = _config(deps.thread_id)
        snapshot = await self.graph.aget_state(config)
        first_turn = not (snapshot.values or {}).get("messages")
        async with deps.db.session(deps.user_id) as s:
            threads = ThreadRepository(s)
            thread = await threads.get(deps.user_id, deps.thread_id)
            if snapshot.interrupts:
                await threads.supersede_pending(deps.user_id, deps.thread_id)
            if thread is not None:
                await threads.touch(thread, title=question[:80] if first_turn else None)
            data_version = await UserRepository(s).cache_version(deps.user_id)
        if snapshot.interrupts:
            # A new message abandons the unanswered confirmation: drop the paused run.
            await self.graph.aupdate_state(config, {"proposal": None}, as_node="confirm")
            yield AgentEvent("proposal_expired", {"reason": "superseded by a new message"})

        if first_turn and self.cache is not None:
            hit = await self.cache.lookup(deps.user_id, CACHE_TASK, data_version, question)
            if hit is not None:
                async for event in self._replay(deps, question, hit.payload, hit.similarity, start):
                    yield event
                return

        ui_events: list[dict[str, Any]] = []
        async for event in self._run({"question": question}, deps, ui_events):
            yield event
        final = await self.state(deps.thread_id)
        interrupted = await self.pending_interrupt(deps.thread_id)
        if first_turn and self.cache is not None and interrupted is None and self._cacheable(final):
            await self.cache.store(
                deps.user_id,
                CACHE_TASK,
                data_version,
                question,
                {
                    "answer": final.get("answer"),
                    "ui": ui_events,
                    "grounding": final.get("grounding"),
                },
            )
        yield self._done(deps, final, start, interrupted is not None, cached=False)

    async def resume(self, deps: AgentDeps, decision: dict[str, Any]) -> AsyncIterator[AgentEvent]:
        start = time.perf_counter()
        pending = await self.pending_interrupt(deps.thread_id)
        if pending is None:
            yield AgentEvent(
                "error",
                {"code": "nothing_to_resume", "message": "no action is waiting for confirmation"},
            )
            return
        if decision.get("proposal_id") not in (None, pending.get("proposal_id")):
            yield AgentEvent(
                "error",
                {"code": "proposal_mismatch", "message": "that proposal is no longer pending"},
            )
            return
        async for event in self._run(Command(resume=decision), deps, []):
            yield event
        final = await self.state(deps.thread_id)
        yield self._done(deps, final, start, interrupted=False, cached=False)

    async def replay(self, deps: AgentDeps, checkpoint_id: str) -> AsyncIterator[AgentEvent]:
        """Time-travel: re-execute from a past checkpoint; LangGraph forks a new branch."""
        start = time.perf_counter()
        config: RunnableConfig = {
            "configurable": {"thread_id": deps.thread_id, "checkpoint_id": checkpoint_id},
            "recursion_limit": 60,
        }
        snapshot = await self.graph.aget_state(config)
        if not snapshot.values:
            yield AgentEvent("error", {"code": "not_found", "message": "unknown checkpoint"})
            return
        yield AgentEvent("node_start", {"node": "replay", "checkpoint_id": checkpoint_id})
        async for event in self._run(None, deps, [], config=config):
            yield event
        final = await self.state(deps.thread_id)
        interrupted = await self.pending_interrupt(deps.thread_id)
        yield self._done(deps, final, start, interrupted is not None, cached=False)

    async def _run(
        self,
        payload: Any,
        deps: AgentDeps,
        ui_events: list[dict[str, Any]],
        config: RunnableConfig | None = None,
    ) -> AsyncIterator[AgentEvent]:
        try:
            async for mode, chunk in self.graph.astream(
                payload,
                config or _config(deps.thread_id),
                context=deps,
                stream_mode=STREAM_MODES,
            ):
                if mode == "custom" and isinstance(chunk, dict) and "event" in chunk:
                    data = {k: v for k, v in chunk.items() if k != "event"}
                    if chunk["event"] == "tool_result" and "ui" in chunk:
                        ui_events.append(data)
                    yield AgentEvent(str(chunk["event"]), data)
                elif mode == "updates" and isinstance(chunk, dict) and "__interrupt__" in chunk:
                    for item in chunk["__interrupt__"]:
                        yield AgentEvent("interrupt", dict(item.value))
        except DecisionError as exc:
            yield AgentEvent("error", {"code": "invalid_decision", "message": str(exc)})
        except Exception as exc:
            log.exception("agent.run_failed")
            AGENT_REQUESTS.labels("unknown", "error").inc()
            yield AgentEvent(
                "error",
                {"code": "internal_error", "message": f"{type(exc).__name__} while answering"},
            )

    async def _replay(
        self,
        deps: AgentDeps,
        question: str,
        payload: dict[str, Any],
        similarity: float,
        start: float,
    ) -> AsyncIterator[AgentEvent]:
        yield AgentEvent("node_start", {"node": "semantic_cache", "similarity": similarity})
        for ui in payload.get("ui", []):
            yield AgentEvent("tool_result", {**ui, "cached": True})
        collector = _Collector()
        answer = str(payload.get("answer") or "")
        stream_text(answer, collector)
        for e in collector.events:
            yield AgentEvent("token", {"text": e["text"]})
        await self.graph.aupdate_state(
            _config(deps.thread_id),
            {
                "question": question,
                "answer": answer,
                "proposal": None,
                "halted": None,
                "blocked": None,
                "grounding": payload.get("grounding"),
                "messages": [
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": answer},
                ],
            },
            as_node="finalize",
        )
        AGENT_REQUESTS.labels("cache", "ok").inc()
        yield AgentEvent(
            "done",
            {
                "cached": True,
                "grounded": True,
                "usage": self._usage(deps),
                "latency_ms": round((time.perf_counter() - start) * 1000, 1),
            },
        )

    @staticmethod
    def _cacheable(state: FinPilotState) -> bool:
        route = (state.get("intent") or {}).get("route")
        grounding = state.get("grounding") or {}
        return bool(
            state.get("answer")
            and route not in (None, "smalltalk", "out_of_scope")
            and not state.get("halted")
            and not state.get("blocked")
            and not state.get("proposal")
            and grounding.get("grounded")
            and not grounding.get("stripped")
        )

    @staticmethod
    def _usage(deps: AgentDeps) -> dict[str, Any]:
        b = deps.budget
        return {"tokens": b.tokens, "cost_usd": float(b.cost_usd), "llm_calls": b.llm_calls}

    def _done(
        self, deps: AgentDeps, state: FinPilotState, start: float, interrupted: bool, cached: bool
    ) -> AgentEvent:
        route = str((state.get("intent") or {}).get("route", "none"))
        outcome = (
            "halted"
            if state.get("halted")
            else "blocked"
            if state.get("blocked")
            else "interrupted"
            if interrupted
            else "ok"
        )
        AGENT_REQUESTS.labels(route, outcome).inc()
        grounding = state.get("grounding") or {}
        return AgentEvent(
            "done",
            {
                "cached": cached,
                "route": route,
                "outcome": outcome,
                "halted": state.get("halted"),
                "grounded": grounding.get("grounded", True),
                "awaiting_confirmation": interrupted,
                "steps": [s["agent"] for s in state.get("step_results", [])],
                "usage": self._usage(deps),
                "latency_ms": round((time.perf_counter() - start) * 1000, 1),
            },
        )
