"""Tool framework: typed arguments and results, structured errors, one retry for transient
failures, and an approval flag for anything that writes (ADR-0006, human-in-the-loop)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.errors import FinPilotError, NotFoundError, ValidationFailedError
from app.db.session import Database
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.observability.metrics import TOOL_CALLS, TOOL_LATENCY
from app.observability.tracing import span

log = structlog.get_logger(__name__)


class ToolError(Exception):
    """An error the model can see and act on (fix arguments, try another tool, tell the user)."""

    def __init__(
        self, code: str, message: str, *, retryable: bool = False, hint: str | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.hint = hint

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        return out


@dataclass
class ToolContext:
    user_id: uuid.UUID
    db: Database
    gateway: LLMGateway | None = None
    services: dict[str, Any] = field(default_factory=dict)
    call: CallContext = field(default_factory=CallContext)


class ActionPreview(BaseModel):
    """What a write tool will do, shown to the user for approval before it runs."""

    tool: str
    summary: str
    details: dict[str, Any]
    arguments: dict[str, Any]


Handler = Callable[[ToolContext, Any], Awaitable[BaseModel]]
Previewer = Callable[[ToolContext, Any], Awaitable[ActionPreview]]


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler
    requires_approval: bool = False
    preview: Previewer | None = None
    tags: frozenset[str] = frozenset()

    def spec(self) -> dict[str, Any]:
        schema = simplify_schema(self.args_model.model_json_schema())
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": schema},
        }

    def parse_args(self, raw: dict[str, Any] | str | None) -> BaseModel:
        if isinstance(raw, str):
            try:
                raw = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError as exc:
                raise ToolError(
                    "invalid_arguments", f"arguments are not valid JSON: {exc}"
                ) from exc
        try:
            return self.args_model.model_validate(unwrap_values(raw or {}))
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            raise ToolError("invalid_arguments", problems) from exc


_WRAPPER_KEYS = {"value", "type", "format", "description", "title"}


def unwrap_values(obj: Any) -> Any:
    """Small models sometimes echo the schema: {"type": "string", "value": "2026-10"}."""
    if isinstance(obj, dict):
        if "value" in obj and set(obj) <= _WRAPPER_KEYS:
            return unwrap_values(obj["value"])
        return {k: unwrap_values(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [unwrap_values(v) for v in obj]
    return obj


def simplify_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline $refs, drop titles and collapse `X | None` so small models see a flat schema."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            any_of = node.get("anyOf")
            if isinstance(any_of, list):
                non_null = [o for o in any_of if o.get("type") != "null"]
                if len(non_null) == 1 and len(non_null) < len(any_of):
                    merged = {**{k: v for k, v in node.items() if k != "anyOf"}, **non_null[0]}
                    return walk(merged)
            return {k: walk(v) for k, v in node.items() if k not in ("title", "$defs")}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    out: dict[str, Any] = walk(schema)
    return out


@dataclass
class ToolResult:
    tool: str
    ok: bool
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    attempts: int = 1
    latency_ms: float = 0.0

    def content(self) -> str:
        """Text sent back to the model as the tool message."""
        return json.dumps(self.data if self.ok else self.error, default=str, ensure_ascii=False)


def _translate(exc: Exception) -> ToolError:
    if isinstance(exc, ToolError):
        return exc
    if isinstance(exc, NotFoundError):
        return ToolError("not_found", str(exc))
    if isinstance(exc, ValidationFailedError | ValueError):
        return ToolError("invalid_arguments", str(exc))
    if isinstance(exc, FinPilotError):
        return ToolError(exc.code, str(exc))
    if isinstance(exc, OperationalError | asyncio.TimeoutError | LLMUnavailableError):
        return ToolError(
            "unavailable", "a backing service is temporarily unavailable", retryable=True
        )
    if isinstance(exc, DBAPIError) and exc.connection_invalidated:
        return ToolError("unavailable", "database connection lost", retryable=True)
    return ToolError("internal_error", f"{type(exc).__name__} while running the tool")


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None, *, retries: int = 1) -> None:
        self._tools: dict[str, Tool] = {}
        self.retries = retries
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool {tool.name!r}")
        if tool.requires_approval and tool.preview is None:
            raise ValueError(f"write tool {tool.name!r} needs a preview for approval")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolError(
                "unknown_tool",
                f"no tool named {name!r}",
                hint=f"available: {', '.join(self.names())}",
            ) from None

    def names(self, tag: str | None = None) -> list[str]:
        return [n for n, t in self._tools.items() if tag is None or tag in t.tags]

    def specs(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        return [self._tools[n].spec() for n in (names or self.names())]

    async def preview(
        self, name: str, raw_args: dict[str, Any] | str | None, ctx: ToolContext
    ) -> ActionPreview:
        tool = self.get(name)
        if tool.preview is None:
            raise ToolError("not_a_write_tool", f"{name} does not need approval")
        args = tool.parse_args(raw_args)
        try:
            return await tool.preview(ctx, args)
        except Exception as exc:
            raise _translate(exc) from exc

    async def invoke(
        self, name: str, raw_args: dict[str, Any] | str | None, ctx: ToolContext
    ) -> ToolResult:
        with span(f"tool {name}", **{"finpilot.tool": name, "finpilot.agent": ctx.call.agent}) as s:
            result = await self._invoke(name, raw_args, ctx)
            s.set_attribute("finpilot.tool.ok", result.ok)
            s.set_attribute("finpilot.tool.attempts", result.attempts)
            if not result.ok and result.error:
                s.set_attribute("finpilot.tool.error", str(result.error.get("error")))
        return result

    async def _invoke(
        self, name: str, raw_args: dict[str, Any] | str | None, ctx: ToolContext
    ) -> ToolResult:
        start = time.perf_counter()
        attempts = 0
        try:
            tool = self.get(name)
            args = tool.parse_args(raw_args)
            while True:
                attempts += 1
                try:
                    output = await tool.handler(ctx, args)
                    break
                except Exception as exc:
                    error = _translate(exc)
                    if not error.retryable or attempts > self.retries:
                        if error.code == "internal_error":
                            log.exception("tool.failed", tool=name)
                        raise error from exc
                    log.warning("tool.retry", tool=name, code=error.code)
            result = ToolResult(name, True, data=output.model_dump(mode="json"), attempts=attempts)
        except ToolError as err:
            result = ToolResult(name, False, error=err.as_dict(), attempts=max(attempts, 1))
        result.latency_ms = round((time.perf_counter() - start) * 1000, 1)
        TOOL_CALLS.labels(
            name, "ok" if result.ok else str(result.error and result.error["error"])
        ).inc()
        TOOL_LATENCY.labels(name).observe(result.latency_ms / 1000)
        return result
