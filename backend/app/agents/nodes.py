"""Graph nodes (ARCHITECTURE §5). Each node is wrapped by ``node()`` which emits a node_start
event, enforces the per-turn step limit and turns budget/limit errors into a graceful halt."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import wraps
from typing import Any

import structlog
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.deps import AgentDeps
from app.agents.grounding import check_grounding
from app.agents.react import Emit, LimitExceededError, run_specialist
from app.agents.specialists import SPECIALISTS
from app.agents.state import (
    ChatMessage,
    FinPilotState,
    Intent,
    LedgerEntry,
    Plan,
    Proposal,
    StepResult,
)
from app.agents.ui import citations, proposal_card
from app.core.clock import today
from app.db.models import ActionProposal, ProposalStatus
from app.llm.budget import BudgetExceededError
from app.llm.gateway import LLMUnavailableError, Message, StructuredOutputError
from app.observability.metrics import GROUNDED_ANSWERS
from app.observability.tracing import span
from app.prompts import render_prompt

log = structlog.get_logger(__name__)
Update = dict[str, Any]
NodeFn = Callable[[FinPilotState, Runtime[AgentDeps]], Awaitable[Update]]

HALT_MESSAGE = "I couldn't finish this within the limits for a single request."
UNVERIFIED_MESSAGE = (
    "I couldn't produce an answer whose numbers I could verify against your data. "
    "The tool results are shown above; try asking a narrower question."
)
TOKEN_CHUNK = 24


def emitter() -> Emit:
    try:
        return get_stream_writer()
    except RuntimeError:  # called outside a streaming graph run (unit tests)
        return lambda _event: None


def node(name: str) -> Callable[[NodeFn], NodeFn]:
    def wrap(fn: NodeFn) -> NodeFn:
        @wraps(fn)
        async def inner(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
            deps = runtime.context
            steps = state.get("steps", 0) + 1
            emitter()({"event": "node_start", "node": name, "ts": datetime.now(UTC).isoformat()})
            if steps > deps.limits.max_steps:
                return {"halted": "steps", "steps": steps, "draft": _partial(state)}
            try:
                with span(f"agent.{name}", **{"finpilot.thread_id": deps.thread_id}):
                    update = await fn(state, runtime)
            except (BudgetExceededError, LimitExceededError) as exc:
                what = (
                    exc.what if isinstance(exc, (BudgetExceededError, LimitExceededError)) else ""
                )
                log.info("agent.halted", node=name, limit=what)
                return {"halted": what, "steps": steps, "draft": _partial(state)}
            except LLMUnavailableError:
                log.warning("agent.llm_unavailable", node=name)
                return {
                    "halted": "llm_unavailable",
                    "steps": steps,
                    "draft": "The language model is unavailable right now; please retry.",
                }
            update["steps"] = steps
            return update

        return inner

    return wrap


def _partial(state: FinPilotState) -> str:
    found = [s["answer"] for s in state.get("step_results", []) if s.get("answer")]
    if not found:
        return HALT_MESSAGE
    return HALT_MESSAGE + " Here is what I found so far:\n\n" + "\n\n".join(found)


def _history(state: FinPilotState, turns: int) -> list[Message]:
    msgs = state.get("messages", [])[-2 * turns :]
    return [{"role": m["role"], "content": m["content"]} for m in msgs]


def _evidence(ledger: list[LedgerEntry], limit: int = 8000) -> str:
    items = [
        {"tool": e["tool"], "args": e["args"], "result": e["output"]} for e in ledger if e["ok"]
    ]
    text = json.dumps(items, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…"


# ------------------------------------------------------------------ entry


async def start_turn(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    """Reset per-turn fields (the checkpoint carries the previous turn's values)."""
    return {
        "standalone_question": state.get("question", ""),
        "intent": None,
        "plan": [],
        "step_index": 0,
        "step_results": [],
        "ledger": [],
        "draft": "",
        "answer": "",
        "grounding": None,
        "critic_feedback": None,
        "critic_rounds": 0,
        "proposal": None,
        "blocked": None,
        "halted": None,
        "memories": [],
        "tool_calls": 0,
        "steps": 0,
    }


@node("input_guard")
async def input_guard(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    verdict = await runtime.context.guard.check_input(state["question"], runtime.context)
    if not verdict.allowed:
        return {
            "blocked": {"rule": verdict.rule, "reason": verdict.reason},
            "draft": verdict.message or "I can't help with that request.",
        }
    return {"question": verdict.text or state["question"]}


@node("load_context")
async def load_context(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    update: Update = {}
    if deps.memory is not None:
        update["memories"] = await deps.memory.recall(deps.user_id, state["question"])
    messages = state.get("messages", [])
    keep = 2 * deps.limits.history_turns
    if (
        sum(len(m["content"]) for m in messages) > deps.limits.summarize_after_chars
        and len(messages) > keep
    ):
        old, recent = messages[:-keep], messages[-keep:]
        prompt = render_prompt("memory/summarize", summary=state.get("summary"), messages=old)
        result = await deps.gateway.complete(
            "router", [{"role": "user", "content": prompt}], ctx=deps.call_ctx("memory")
        )
        update["summary"] = result.text.strip()
        update["messages"] = recent
    return update


# ------------------------------------------------------------------ routing


@node("supervisor")
async def supervisor(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    prompt_history = _history(state, 3)
    prompt = render_prompt(
        "supervisor/route",
        question=state["question"],
        history=prompt_history,
        knowledge_enabled="knowledge" in SPECIALISTS,
        document_enabled="document" in SPECIALISTS,
    )

    async def route() -> Intent:
        try:
            return await deps.gateway.structured(
                "router",
                [{"role": "user", "content": prompt}],
                Intent,
                ctx=deps.call_ctx("supervisor"),
            )
        except StructuredOutputError:
            return Intent(route="analyst", standalone_question=state["question"])

    intent, verdict = await asyncio.gather(
        route(), deps.guard.classify_input(state["question"], deps)
    )
    if not verdict.allowed:
        return {
            "blocked": {"rule": verdict.rule, "reason": verdict.reason},
            "draft": verdict.message or "I can't help with that request.",
        }
    if intent.route not in SPECIALISTS and intent.route not in ("smalltalk", "out_of_scope"):
        intent.route = "analyst"
    if not prompt_history or not intent.standalone_question.strip():
        # First turn: the question is already standalone. A small router's "rewrite" can only add
        # errors here (llama3.2:3b once replaced a request with one of its few-shot examples).
        intent.standalone_question = state["question"]
    return {"intent": intent.model_dump(), "standalone_question": intent.standalone_question}


@node("planner")
async def planner(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    intent = state.get("intent") or {}
    question = state.get("standalone_question") or state["question"]
    steps = [{"agent": intent.get("route", "analyst"), "instruction": question}]
    if intent.get("multi_step"):
        prompt = render_prompt(
            "orchestrator/plan",
            question=question,
            today=today().isoformat(),
            max_steps=deps.limits.max_plan_steps,
        )
        try:
            plan = await deps.gateway.structured(
                "analysis",
                [{"role": "user", "content": prompt}],
                Plan,
                ctx=deps.call_ctx("orchestrator"),
            )
            planned = [
                s.model_dump()
                for s in plan.steps[: deps.limits.max_plan_steps]
                if s.agent in SPECIALISTS
            ]
            if planned:
                steps = planned
        except StructuredOutputError:
            log.info("agent.plan_failed_fallback_single_step")
    return {"plan": steps, "step_index": 0}


@node("execute_step")
async def execute_step(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    plan = state["plan"]
    index = state.get("step_index", 0)
    step = plan[index]
    specialist = SPECIALISTS[step["agent"]]
    previous = state.get("step_results", [])
    instruction = step["instruction"]
    if previous:
        found = "\n".join(f"- [{p['agent']}] {p['answer']}" for p in previous)
        instruction = (
            f"Overall request: {state.get('standalone_question')}\n"
            f"Findings so far:\n{found}\n\nYour step: {instruction}"
        )
    emitter()(
        {
            "event": "step",
            "index": index,
            "of": len(plan),
            "agent": specialist.name,
            "instruction": step["instruction"],
        }
    )
    outcome = await run_specialist(
        specialist,
        instruction,
        deps,
        history=_history(state, deps.limits.history_turns) if index == 0 else [],
        summary=state.get("summary"),
        memories=state.get("memories", []),
        tool_calls_so_far=state.get("tool_calls", 0),
        proposal=state.get("proposal"),
        emit=emitter(),
    )
    result: StepResult = {
        "agent": specialist.name,
        "instruction": step["instruction"],
        "answer": outcome.answer,
    }
    update: Update = {
        "step_results": [*previous, result],
        "ledger": [*state.get("ledger", []), *outcome.ledger],
        "tool_calls": state.get("tool_calls", 0) + outcome.tool_calls,
        "step_index": index + 1,
        "proposal": outcome.proposal,
    }
    if len(plan) == 1:
        update["draft"] = outcome.answer
    return update


@node("synthesize")
async def synthesize(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    prompt = render_prompt(
        "synthesizer/answer",
        question=state.get("standalone_question"),
        steps=state.get("step_results", []),
        proposal=state.get("proposal"),
        currency=deps.currency,
        today=today().isoformat(),
    )
    result = await deps.gateway.complete(
        "analysis", [{"role": "user", "content": prompt}], ctx=deps.call_ctx("synthesizer")
    )
    return {"draft": result.text.strip()}


@node("smalltalk")
async def smalltalk(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    prompt = render_prompt("assistant/smalltalk", question=state["question"])
    result = await deps.gateway.complete(
        "router", [{"role": "user", "content": prompt}], ctx=deps.call_ctx("assistant")
    )
    return {"draft": result.text.strip()}


@node("out_of_scope")
async def out_of_scope(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    advice = bool(
        re.search(r"\b(stock|share|fund|crypto|invest|buy|sell)\w*", state["question"], re.I)
    )
    return {
        "draft": render_prompt("assistant/out_of_scope", advice=advice),
        "blocked": {"rule": "out_of_scope", "reason": "supervisor"},
    }


# ------------------------------------------------------------------ verification


class Review(BaseModel):
    ok: bool
    problems: list[str] = Field(default_factory=list)


@node("critic")
async def critic(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    draft = state.get("draft", "")
    ledger = state.get("ledger", [])
    outputs = [e["output"] for e in ledger if e["ok"] and e["output"] is not None]
    report = check_grounding(draft, outputs)
    problems: list[str] = []
    if not report.grounded:
        problems.append(
            "These numbers do not appear in the tool results: " + ", ".join(report.ungrounded)
        )
    multi = len(state.get("plan", [])) > 1
    if not problems and multi and deps.limits.llm_critic and ledger:
        prompt = render_prompt(
            "critic/review",
            question=state.get("standalone_question"),
            evidence=_evidence(ledger),
            draft=draft,
        )
        try:
            review = await deps.gateway.structured(
                "critic",
                [{"role": "user", "content": prompt}],
                Review,
                ctx=deps.call_ctx("critic"),
            )
            if not review.ok:
                problems.extend(review.problems or ["the reviewer rejected the answer"])
        except StructuredOutputError:
            log.info("agent.critic_unparseable")
    grounding = {
        "grounded": report.grounded,
        "checked": report.checked,
        "ungrounded": report.ungrounded,
        "derived": report.derived,
    }
    rounds = state.get("critic_rounds", 0)
    if problems and rounds < deps.limits.max_critic_rounds:
        return {
            "critic_feedback": "\n".join(f"- {p}" for p in problems),
            "critic_rounds": rounds + 1,
            "grounding": grounding,
        }
    if not report.grounded:  # out of retries: never show an unverified number
        draft = strip_ungrounded(draft, report.ungrounded)
        grounding["stripped"] = True
    GROUNDED_ANSWERS.labels(str(report.grounded).lower()).inc()
    return {"critic_feedback": None, "grounding": grounding, "draft": draft}


def strip_ungrounded(text: str, ungrounded: list[str]) -> str:
    """Drop sentences that contain unverified numbers, keeping the answer's line layout."""
    kept_lines: list[str] = []
    for line in text.splitlines():
        marker = re.match(r"\s*(?:[-*•]|\d+[.)]|#+)\s+", line)
        prefix = marker.group(0) if marker else ""
        sentences = re.split(r"(?<=[.!?])\s+", line[len(prefix) :])
        kept = [s for s in sentences if not any(u in s for u in ungrounded)]
        if kept and any(s.strip() for s in kept):
            kept_lines.append(prefix + " ".join(kept))
        elif not line.strip():
            kept_lines.append("")
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip()
    # a heading or list intro with nothing under it is noise
    return result if re.search(r"[A-Za-z]{3,}", result) else UNVERIFIED_MESSAGE


@node("rewrite")
async def rewrite(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    prompt = render_prompt(
        "synthesizer/rewrite",
        feedback=state.get("critic_feedback"),
        evidence=_evidence(state.get("ledger", [])),
        draft=state.get("draft", ""),
        question=state.get("standalone_question"),
        currency=deps.currency,
        today=today().isoformat(),
    )
    result = await deps.gateway.complete(
        "analysis", [{"role": "user", "content": prompt}], ctx=deps.call_ctx("synthesizer")
    )
    return {"draft": result.text.strip()}


@node("output_guard")
async def output_guard(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    verdict = await runtime.context.guard.check_output(state.get("draft", ""), runtime.context)
    if not verdict.allowed:
        return {
            "draft": verdict.message or "I can't share that answer.",
            "blocked": {"rule": verdict.rule, "reason": verdict.reason},
        }
    return {"draft": verdict.text if verdict.text is not None else state.get("draft", "")}


# ------------------------------------------------------------------ output


def stream_text(text: str, emit: Emit) -> None:
    """Release the verified answer to the client as token events."""
    words = re.findall(r"\S+\s*", text)
    for i in range(0, len(words), TOKEN_CHUNK):
        emit({"event": "token", "text": "".join(words[i : i + TOKEN_CHUNK])})


_HEADLINE_LABEL = re.compile(r"^\s*(\*\*)?headline(\*\*)?\s*:\s*(\*\*)?\s*", re.IGNORECASE)


def tidy_answer(answer: str) -> str:
    """Drop a leading "Headline:" label: small models sometimes echo the tool field's name when
    told to start with a tool's code-written headline."""
    return _HEADLINE_LABEL.sub("", answer, count=1)


async def finalize(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    emit = emitter()
    emit({"event": "node_start", "node": "finalize", "ts": datetime.now(UTC).isoformat()})
    answer = tidy_answer(state.get("draft") or HALT_MESSAGE)
    stream_text(answer, emit)
    for c in citations(state.get("ledger", [])):
        emit({"event": "citation", **c})
    messages: list[ChatMessage] = [
        *state.get("messages", []),
        {"role": "user", "content": state["question"]},
        {"role": "assistant", "content": answer},
    ]
    return {"answer": answer, "messages": messages}


# ------------------------------------------------------------------ human in the loop


@node("propose")
async def propose(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    """Persist the proposal (audit trail) before interrupting. Runs once: the interrupt lives in
    the next node, which LangGraph re-executes from its start on resume."""
    deps = runtime.context
    proposal = dict(state["proposal"] or {})
    async with deps.db.session(deps.user_id) as s:
        row = ActionProposal(
            user_id=deps.user_id,
            thread_id=deps.thread_id,
            tool=proposal["tool"],
            args=proposal["args"],
            summary=proposal["summary"],
            status=ProposalStatus.PENDING,
        )
        s.add(row)
        await s.flush()
        proposal["id"] = str(row.id)
    return {"proposal": proposal}


class DecisionError(ValueError):
    pass


@node("confirm")
async def confirm(state: FinPilotState, runtime: Runtime[AgentDeps]) -> Update:
    deps = runtime.context
    proposal: Proposal = dict(state["proposal"] or {})  # type: ignore[assignment]
    decision = interrupt(
        {
            "proposal_id": proposal["id"],
            "tool": proposal["tool"],
            "args": proposal["args"],
            "summary": proposal["summary"],
            "ui": proposal_card(dict(proposal)),
        }
    )
    approved = _parse_decision(decision, str(proposal["id"]))
    emit = emitter()
    result: dict[str, Any] | None = None
    if approved:
        res = await deps.registry.invoke(proposal["tool"], proposal["args"], deps.tool_ctx("hitl"))
        status = ProposalStatus.EXECUTED if res.ok else ProposalStatus.FAILED
        result = res.data if res.ok else res.error
        if res.ok:
            text = f"Done — {proposal['summary'][0].lower()}{proposal['summary'][1:]}."
        else:
            message = (res.error or {}).get("message", "unknown error")
            text = f"I couldn't complete that: {message}."
        emit(
            {
                "event": "tool_result",
                "id": f"hitl:{proposal['id']}",
                "tool": proposal["tool"],
                "ok": res.ok,
            }
        )
    else:
        status = ProposalStatus.REJECTED
        text = "Okay, I won't make that change."
    async with deps.db.session(deps.user_id) as s:
        row = await s.scalar(select(ActionProposal).where(ActionProposal.id == proposal["id"]))
        if row is not None:
            row.status = status
            row.result = result
            row.decided_at = datetime.now(UTC)
    proposal["status"] = status.value
    stream_text(text, emit)
    messages = [*state.get("messages", []), {"role": "assistant", "content": text}]
    return {"proposal": proposal, "answer": text, "messages": messages}


def _parse_decision(decision: Any, proposal_id: str) -> bool:
    if isinstance(decision, dict):
        if decision.get("proposal_id") not in (None, proposal_id):
            raise DecisionError("decision is for a different proposal")
        value = decision.get("decision")
    else:
        value = decision
    if value in ("approve", "approved", True):
        return True
    if value in ("reject", "rejected", False):
        return False
    raise DecisionError(f"decision must be 'approve' or 'reject', got {value!r}")
