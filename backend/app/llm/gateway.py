"""The single entry point for every LLM and embedding call (ADR-0002).

Responsibilities: task -> model routing with fallback chains, timeouts and retries (LiteLLM),
structured output with a validation-repair retry, PII redaction before any non-local model,
per-request budgets, and usage/cost recording.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.logging import get_logger
from app.llm.budget import CallContext
from app.llm.config import ModelsConfig, ModelSpec
from app.observability.metrics import LLM_COST, LLM_ERRORS, LLM_LATENCY, LLM_TOKENS
from app.observability.tracing import span

log = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)
Message = dict[str, Any]
_JSON_BLOCK = re.compile(r"\{.*\}|\[.*\]", re.S)


class LLMUnavailableError(Exception):
    """Every model in the task's fallback chain failed."""


class StructuredOutputError(Exception):
    """The model did not return valid structured output after repair attempts."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""

    def as_message_part(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": self.raw_arguments or json.dumps(self.arguments),
            },
        }


@dataclass
class LLMResult:
    text: str
    model: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    latency_ms: float = 0.0
    finish_reason: str | None = None

    def assistant_message(self) -> Message:
        msg: Message = {"role": "assistant", "content": self.text or ""}
        if self.tool_calls:
            msg["tool_calls"] = [tc.as_message_part() for tc in self.tool_calls]
        return msg


@dataclass(frozen=True)
class UsageRecord:
    task: str
    model: str
    ctx: CallContext
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: float
    success: bool
    error: str | None = None
    cache_hit: bool = False


class UsageSink(Protocol):
    async def record(self, record: UsageRecord) -> None: ...


class Redactor(Protocol):
    def redact(self, text: str) -> str: ...


def _parse_tool_calls(message: Any) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for i, tc in enumerate(getattr(message, "tool_calls", None) or []):
        fn = tc.function
        raw = fn.arguments if isinstance(fn.arguments, str) else json.dumps(fn.arguments or {})
        try:
            args = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            args = {"__unparsed__": raw}
        calls.append(
            ToolCall(id=tc.id or f"call_{i}", name=fn.name, arguments=args, raw_arguments=raw)
        )
    return calls


def extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = _JSON_BLOCK.search(text)
        if not match:
            raise
        return json.loads(match.group(0))


def require_all(node: Any) -> Any:
    """Mark every object property required (nullable ones still accept null).

    Pydantic leaves defaulted fields out of ``required``; grammar-constrained decoders (Ollama,
    llama.cpp) then let the model skip them, silently dropping fields such as a receipt date or
    the self-reported confidences. Defaults still apply when the reply is validated.
    """
    if isinstance(node, dict):
        out = {k: require_all(v) for k, v in node.items()}
        if out.get("type") == "object" and isinstance(out.get("properties"), dict):
            out["required"] = list(out["properties"])
        return out
    if isinstance(node, list):
        return [require_all(v) for v in node]
    return node


class LLMGateway:
    def __init__(
        self, config: ModelsConfig, sink: UsageSink | None = None, redactor: Redactor | None = None
    ) -> None:
        self.config = config
        self.sink = sink
        self.redactor = redactor

    # ------------------------------------------------------------------ chat

    async def complete(
        self,
        task: str,
        messages: Sequence[Message],
        *,
        ctx: CallContext | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        import litellm
        from opentelemetry.trace import Status, StatusCode

        ctx = ctx or CallContext()
        if ctx.budget is not None:
            ctx.budget.check()
        errors: list[str] = []
        for spec in self.config.chain(task):
            params = self._params(spec, temperature, max_tokens)
            if tools:
                params["tools"] = list(tools)
                if tool_choice is not None:
                    params["tool_choice"] = tool_choice
            if response_format is not None and spec.structured == "schema":
                params["response_format"] = response_format
            sent = self._prepare(messages, spec)
            start = time.perf_counter()
            with span(
                f"chat {spec.model}",
                **{
                    "gen_ai.operation.name": "chat",
                    "gen_ai.system": spec.model.split("/")[0],
                    "gen_ai.request.model": spec.model,
                    "finpilot.task": task,
                    "finpilot.agent": ctx.agent,
                    "finpilot.tools": len(tools or []),
                },
            ) as s:
                failure: Exception | None = None
                try:
                    resp = await litellm.acompletion(messages=sent, **params)
                except Exception as exc:  # provider errors vary widely; fall through the chain
                    s.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                    failure = exc
                else:
                    usage = getattr(resp, "usage", None)
                    s.set_attribute(
                        "gen_ai.usage.input_tokens", getattr(usage, "prompt_tokens", 0) or 0
                    )
                    s.set_attribute(
                        "gen_ai.usage.output_tokens", getattr(usage, "completion_tokens", 0) or 0
                    )
            if failure is not None:
                latency = (time.perf_counter() - start) * 1000
                LLM_ERRORS.labels(task, spec.model).inc()
                errors.append(f"{spec.model}: {type(failure).__name__}: {str(failure)[:200]}")
                log.warning(
                    "llm.call_failed", task=task, model=spec.model, error=type(failure).__name__
                )
                await self._record(
                    task, spec.model, ctx, 0, 0, Decimal(0), latency, False, str(failure)[:500]
                )
                continue
            latency = (time.perf_counter() - start) * 1000
            result = self._result(resp, spec, latency)
            await self._record(
                task,
                spec.model,
                ctx,
                result.prompt_tokens,
                result.completion_tokens,
                result.cost_usd,
                latency,
                True,
                None,
            )
            return result
        raise LLMUnavailableError(f"all models failed for task {task!r}: " + " | ".join(errors))

    async def structured(
        self,
        task: str,
        messages: Sequence[Message],
        schema: type[T],
        *,
        ctx: CallContext | None = None,
        repair_attempts: int = 1,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> T:
        """Ask for JSON matching `schema`; on invalid output, show the error and retry."""
        json_schema = require_all(schema.model_json_schema())
        instruction = (
            "Respond with a single JSON object that validates against this JSON Schema. "
            "No prose, no markdown fences.\n" + json.dumps(json_schema)
        )
        convo: list[Message] = [{"role": "system", "content": instruction}, *messages]
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "schema": json_schema},
        }
        last_error = ""
        for _attempt in range(repair_attempts + 1):
            result = await self.complete(
                task,
                convo,
                ctx=ctx,
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            try:
                return schema.model_validate(extract_json(result.text))
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = str(exc)[:800]
                convo = [
                    *convo,
                    {"role": "assistant", "content": result.text},
                    {
                        "role": "user",
                        "content": f"That was invalid: {last_error}\nReturn corrected JSON only.",
                    },
                ]
        raise StructuredOutputError(f"{schema.__name__}: {last_error}")

    # ------------------------------------------------------------------ embeddings

    async def embed(
        self, texts: Sequence[str], *, ctx: CallContext | None = None, batch_size: int = 64
    ) -> list[list[float]]:
        import litellm

        if not texts:
            return []
        ctx = ctx or CallContext()
        errors: list[str] = []
        for spec in self.config.chain("embeddings"):
            params = self._params(spec, None, None)
            params.pop("max_tokens", None)
            params.pop("temperature", None)
            vectors: list[list[float]] = []
            start = time.perf_counter()
            try:
                for i in range(0, len(texts), batch_size):
                    batch = [self._redact_text(t, spec) for t in texts[i : i + batch_size]]
                    resp = await litellm.aembedding(input=batch, **params)
                    vectors.extend([list(map(float, d["embedding"])) for d in resp.data])
            except Exception as exc:
                LLM_ERRORS.labels("embeddings", spec.model).inc()
                errors.append(f"{spec.model}: {type(exc).__name__}: {str(exc)[:200]}")
                continue
            latency = (time.perf_counter() - start) * 1000
            LLM_LATENCY.labels("embeddings", spec.model).observe(latency / 1000)
            return vectors
        raise LLMUnavailableError("all embedding models failed: " + " | ".join(errors))

    # ------------------------------------------------------------------ helpers

    def _params(
        self, spec: ModelSpec, temperature: float | None, max_tokens: int | None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": spec.model,
            "timeout": spec.timeout_s or self.config.timeout_s,
            "num_retries": self.config.retries,
        }
        if spec.sampling:
            params["temperature"] = (
                temperature
                if temperature is not None
                else (spec.temperature if spec.temperature is not None else self.config.temperature)
            )
        if spec.api_base:
            params["api_base"] = spec.api_base
        if max_tokens or spec.max_tokens:
            params["max_tokens"] = max_tokens or spec.max_tokens
        params.update(spec.extra_params())
        return params

    def _redact_text(self, text: str, spec: ModelSpec) -> str:
        if self.redactor is None or spec.is_local:
            return text
        return self.redactor.redact(text)

    def _prepare(self, messages: Sequence[Message], spec: ModelSpec) -> list[Message]:
        if self.redactor is None or spec.is_local:
            return [dict(m) for m in messages]
        out: list[Message] = []
        for m in messages:
            m2 = dict(m)
            content = m2.get("content")
            if isinstance(content, str):
                m2["content"] = self.redactor.redact(content)
            elif isinstance(content, list):
                m2["content"] = [
                    {**part, "text": self.redactor.redact(part["text"])}
                    if isinstance(part, dict) and part.get("type") == "text"
                    else part
                    for part in content
                ]
            out.append(m2)
        return out

    def _result(self, resp: Any, spec: ModelSpec, latency_ms: float) -> LLMResult:
        import litellm

        choice = resp.choices[0]
        message = choice.message
        usage = getattr(resp, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        try:
            cost = Decimal(str(litellm.completion_cost(completion_response=resp) or 0))
        except Exception:
            cost = Decimal(0)
        return LLMResult(
            text=message.content or "",
            model=spec.model,
            tool_calls=_parse_tool_calls(message),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
            finish_reason=getattr(choice, "finish_reason", None),
        )

    async def _record(
        self,
        task: str,
        model: str,
        ctx: CallContext,
        prompt_tokens: int,
        completion_tokens: int,
        cost: Decimal,
        latency_ms: float,
        success: bool,
        error: str | None,
    ) -> None:
        LLM_LATENCY.labels(task, model).observe(latency_ms / 1000)
        if success:
            LLM_TOKENS.labels(task, model, "prompt").inc(prompt_tokens)
            LLM_TOKENS.labels(task, model, "completion").inc(completion_tokens)
            LLM_COST.labels(task, model).inc(float(cost))
        if ctx.budget is not None and success:
            ctx.budget.add(prompt_tokens + completion_tokens, cost)
        if self.sink is not None:
            try:
                await self.sink.record(
                    UsageRecord(
                        task,
                        model,
                        ctx,
                        prompt_tokens,
                        completion_tokens,
                        cost,
                        latency_ms,
                        success,
                        error,
                    )
                )
            except Exception as exc:  # usage accounting must never break a user request
                log.warning("llm.usage_record_failed", error=type(exc).__name__)
