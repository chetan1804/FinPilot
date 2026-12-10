"""A scripted stand-in for LLMGateway: tests decide exactly what the 'model' says."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel

from app.llm.budget import CallContext
from app.llm.gateway import LLMResult, ToolCall

Responder = Callable[[list[dict[str, Any]]], LLMResult | BaseModel | dict[str, Any] | str]


def tool_call(tool: str, /, **args: Any) -> LLMResult:
    return LLMResult(
        text="",
        model="fake",
        tool_calls=[ToolCall(f"call_{tool}", tool, args)],
        prompt_tokens=50,
        completion_tokens=10,
    )


def text(content: str) -> LLMResult:
    return LLMResult(text=content, model="fake", prompt_tokens=50, completion_tokens=20)


def last_tool_output(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for m in reversed(messages):
        if m.get("role") == "tool":
            return dict(json.loads(m["content"]))
    raise AssertionError("no tool result in conversation")


class ScriptedGateway:
    """Responses are queued per agent name (ctx.agent); each item is a value or a callable that
    receives the messages. Records every call."""

    def __init__(self, script: dict[str, list[Any]]) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[tuple[str, str, list[dict[str, Any]]]] = []

    def _next(self, agent: str, messages: list[dict[str, Any]]) -> Any:
        queue = self.script.get(agent)
        if not queue:
            raise AssertionError(f"unexpected LLM call for agent {agent!r}")
        item = queue.pop(0)
        return item(messages) if callable(item) else item

    async def complete(
        self,
        task: str,
        messages: Sequence[dict[str, Any]],
        *,
        ctx: CallContext | None = None,
        **_: Any,
    ) -> LLMResult:
        agent = (ctx.agent if ctx else None) or task
        msgs = list(messages)
        self.calls.append((task, agent, msgs))
        out = self._next(agent, msgs)
        result = text(out) if isinstance(out, str) else out
        if ctx and ctx.budget is not None:
            ctx.budget.check()
            ctx.budget.add(result.prompt_tokens + result.completion_tokens, result.cost_usd)
        return result

    async def structured(
        self,
        task: str,
        messages: Sequence[dict[str, Any]],
        schema: type[Any],
        *,
        ctx: CallContext | None = None,
        **_: Any,
    ) -> Any:
        agent = (ctx.agent if ctx else None) or task
        msgs = list(messages)
        self.calls.append((task, agent, msgs))
        out = self._next(agent, msgs)
        if ctx and ctx.budget is not None:
            ctx.budget.check()
            ctx.budget.add(60, ctx.budget.cost_usd * 0)
        return out if isinstance(out, schema) else schema.model_validate(out)

    async def embed(self, texts: Sequence[str], **_: Any) -> list[list[float]]:
        return [[float(len(t)), 1.0] for t in texts]

    def agents_called(self) -> list[str]:
        return [a for _, a, _ in self.calls]
