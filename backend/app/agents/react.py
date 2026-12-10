"""ReAct loop for one specialist: model -> tool calls (run concurrently) -> model ... -> answer.

Write tools are never executed here: their preview becomes the turn's single pending proposal
and the model is told it awaits the user's confirmation (ADR-0006).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.agents.deps import AgentDeps
from app.agents.specialists import Specialist
from app.agents.state import LedgerEntry, Proposal
from app.agents.ui import ui_payload
from app.core.clock import today
from app.llm.gateway import Message, ToolCall
from app.prompts import render_prompt
from app.tools.base import ToolError, ToolResult

log = structlog.get_logger(__name__)
Emit = Callable[[dict[str, Any]], None]
MAX_TOOL_CONTENT = 6000
MAX_FAILURES_PER_TOOL = 2


class LimitExceededError(Exception):
    def __init__(self, what: str) -> None:
        super().__init__(f"{what} limit reached")
        self.what = what


@dataclass
class SpecialistOutcome:
    answer: str
    ledger: list[LedgerEntry] = field(default_factory=list)
    proposal: Proposal | None = None
    tool_calls: int = 0


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TOOL_CONTENT else text[:MAX_TOOL_CONTENT] + ' …"[truncated]"'


def _text_tool_call(text: str, allowed: set[str]) -> ToolCall | None:
    """Small local models sometimes print a tool call as JSON instead of using the API field."""
    stripped = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        obj = json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    name = obj.get("name") or obj.get("tool")
    args = obj.get("arguments", obj.get("parameters", obj.get("args", {})))
    if name in allowed and isinstance(args, dict):
        return ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=str(name), arguments=args)
    return None


def system_messages(
    specialist: Specialist, deps: AgentDeps, summary: str | None, memories: list[str]
) -> list[Message]:
    system = render_prompt(specialist.prompt_key, currency=deps.currency, today=today().isoformat())
    if memories:
        system += "\n\nWhat you remember about this user:\n" + "\n".join(f"- {m}" for m in memories)
    if summary:
        system += f"\n\nSummary of the earlier conversation:\n{summary}"
    return [{"role": "system", "content": system}]


async def run_specialist(
    specialist: Specialist,
    instruction: str,
    deps: AgentDeps,
    *,
    history: list[Message],
    summary: str | None,
    memories: list[str],
    tool_calls_so_far: int,
    proposal: Proposal | None,
    emit: Emit,
) -> SpecialistOutcome:
    registry = deps.registry
    available = [t for t in specialist.tools if t in registry.names()]
    failures: dict[str, int] = {}
    outcome = SpecialistOutcome(answer="", proposal=proposal)
    messages: list[Message] = [
        *system_messages(specialist, deps, summary, memories),
        *history,
        {"role": "user", "content": instruction},
    ]
    ctx = deps.call_ctx(specialist.name)
    tool_ctx = deps.tool_ctx(specialist.name)

    async def execute(calls: list[ToolCall], text: str, usable: list[str]) -> None:
        """Run tool calls and record them: events, ledger (grounding, citations), messages."""
        if tool_calls_so_far + outcome.tool_calls + len(calls) > deps.limits.max_tool_calls:
            raise LimitExceededError("tool call")
        outcome.tool_calls += len(calls)
        assistant: Message = {
            "role": "assistant",
            "content": text,
            "tool_calls": [c.as_message_part() for c in calls],
        }
        messages.append(assistant)
        for call in calls:
            emit(
                {
                    "event": "tool_call",
                    "id": call.id,
                    "tool": call.name,
                    "args": call.arguments,
                    "agent": specialist.name,
                }
            )

        results = await asyncio.gather(
            *(_run_call(c, usable, outcome, deps, tool_ctx) for c in calls)
        )
        for call, res in results:
            if not res.ok:
                failures[call.name] = failures.get(call.name, 0) + 1
            entry: LedgerEntry = {
                "id": call.id,
                "tool": call.name,
                "args": call.arguments,
                "ok": res.ok,
                "output": res.data,
                "error": res.error,
                "agent": specialist.name,
            }
            outcome.ledger.append(entry)
            event: dict[str, Any] = {
                "event": "tool_result",
                "id": call.id,
                "tool": call.name,
                "ok": res.ok,
                "latency_ms": res.latency_ms,
            }
            if res.ok and res.data is not None and (ui := ui_payload(call.name, res.data)):
                event["ui"] = ui
            if not res.ok:
                event["error"] = res.error
            emit(event)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "name": call.name,
                    "content": _clip(res.content()),
                }
            )

    if specialist.prefetch and specialist.prefetch in available:
        query = {"query": instruction[:300]}
        await execute(
            [ToolCall(f"prefetch_{specialist.prefetch}", specialist.prefetch, query)], "", available
        )

    for _iteration in range(deps.limits.max_react_iterations):
        usable = [t for t in available if failures.get(t, 0) < MAX_FAILURES_PER_TOOL]
        result = await deps.gateway.complete(
            specialist.task, messages, ctx=ctx, tools=registry.specs(usable) if usable else None
        )
        calls = result.tool_calls
        if not calls and (parsed := _text_tool_call(result.text, set(usable))):
            calls = [parsed]
        if not calls:
            outcome.answer = result.text.strip()
            return outcome
        await execute(calls, result.text or "", usable)

    # Out of iterations: ask for an answer from what has been gathered, without tools.
    messages.append({"role": "user", "content": "Answer now using only the tool results above."})
    final = await deps.gateway.complete(specialist.task, messages, ctx=ctx)
    outcome.answer = final.text.strip()
    return outcome


async def _run_call(
    call: ToolCall, usable: list[str], outcome: SpecialistOutcome, deps: AgentDeps, tool_ctx: Any
) -> tuple[ToolCall, ToolResult]:
    if call.name not in usable:
        err = ToolError(
            "unknown_tool",
            f"{call.name} is not available to you",
            hint=f"use one of: {', '.join(usable)}",
        )
        return call, ToolResult(call.name, False, error=err.as_dict())
    if deps.registry.get(call.name).requires_approval:
        return call, await _propose(call, outcome, deps, tool_ctx)
    return call, await deps.registry.invoke(call.name, call.arguments, tool_ctx)


async def _propose(
    call: ToolCall, outcome: SpecialistOutcome, deps: AgentDeps, tool_ctx: Any
) -> ToolResult:
    if outcome.proposal is not None:
        err = ToolError(
            "one_action_per_turn",
            "an action is already waiting for confirmation",
            hint="tell the user about the pending proposal instead",
        )
        return ToolResult(call.name, False, error=err.as_dict())
    try:
        preview = await deps.registry.preview(call.name, call.arguments, tool_ctx)
    except ToolError as err:
        return ToolResult(call.name, False, error=err.as_dict())
    if outcome.proposal is not None:  # a concurrent call in the same turn won the race
        err = ToolError("one_action_per_turn", "an action is already waiting for confirmation")
        return ToolResult(call.name, False, error=err.as_dict())
    outcome.proposal = {
        "id": None,
        "tool": preview.tool,
        "args": preview.arguments,
        "summary": preview.summary,
        "details": preview.details,
        "status": "pending",
    }
    return ToolResult(
        call.name,
        True,
        data={
            "status": "awaiting_user_confirmation",
            "summary": preview.summary,
            "details": preview.details,
        },
    )
