"""Compose the always-on local layer with the configured provider; record metrics."""

from __future__ import annotations

from app.core.logging import get_logger
from app.core.settings import Settings
from app.guardrails.base import GuardrailProvider, GuardResult, Stage
from app.guardrails.local import LocalGuardrails
from app.guardrails.pii import PiiRedactor
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway
from app.observability.metrics import GUARDRAIL_BLOCKS

log = get_logger(__name__)


class GuardrailPipeline:
    """Local layer first (cheap, deterministic); the provider only sees text the local layer
    allowed, already PII-masked. The first blocking verdict wins."""

    def __init__(self, local: LocalGuardrails, provider: GuardrailProvider | None = None) -> None:
        self.local = local
        self.provider = provider

    @property
    def name(self) -> str:
        return f"local+{self.provider.name}" if self.provider else "local"

    async def check_input(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        """Both phases in sequence (evals, non-graph callers)."""
        screened = await self.screen_input(text, ctx)
        if not screened.allowed:
            return screened
        return _merge(screened, await self.classify_input(screened.redacted_text or text, ctx))

    async def screen_input(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        """Fast phase: PII masking + heuristics, no model call."""
        return _record("input", await self.local.check_input(text, ctx, llm=False))

    async def classify_input(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        """Model phase: LLM classifier + provider rails (the graph runs it beside routing)."""
        result = await self.local.classify_input(text, ctx)
        if result.allowed and self.provider is not None:
            result = _merge(result, await self.provider.check_input(text, ctx))
        return _record("input", result)

    async def check_document(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        result = await self.local.check_document(text, ctx)
        if result.allowed and self.provider is not None:
            result = _merge(result, await self.provider.check_document(text, ctx))
        return _record("document", result)

    async def flag_document(self, text: str) -> bool:
        return not (await self.check_document(text)).allowed

    async def check_output(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        result = await self.local.check_output(text, ctx)
        if result.allowed and self.provider is not None:
            result = _merge(result, await self.provider.check_output(text, ctx))
        return _record("output", result)


def _merge(first: GuardResult, second: GuardResult) -> GuardResult:
    return GuardResult(
        second.allowed,
        first.violations + second.violations,
        second.redacted_text if second.redacted_text is not None else first.redacted_text,
        second.message,
    )


def _record(stage: Stage, result: GuardResult) -> GuardResult:
    blocking = result.blocking
    if not result.allowed and blocking is not None:
        GUARDRAIL_BLOCKS.labels(stage, blocking.rule).inc()
        log.info("guardrails.blocked", stage=stage, rule=blocking.rule, source=blocking.source,
                 detail=(blocking.detail or "")[:200])  # fmt: skip
    for v in result.violations:
        if not v.blocking:
            GUARDRAIL_BLOCKS.labels(stage, v.rule).inc()
    return result


def build_guardrails(
    settings: Settings, gateway: LLMGateway | None, redactor: PiiRedactor | None
) -> GuardrailPipeline:
    local = LocalGuardrails(
        redactor,
        gateway,
        llm_mode=settings.guardrail_llm_mode,
        classifier_task=settings.guardrail_classifier_task,
    )
    provider: GuardrailProvider | None = None
    if settings.guardrail_provider == "nemo" and gateway is not None:
        from app.guardrails.nemo import NemoGuardrails

        provider = NemoGuardrails(gateway)
    elif settings.guardrail_provider == "bedrock":
        from app.guardrails.bedrock import BedrockGuardrails

        if not settings.bedrock_guardrail_id:
            raise ValueError("GUARDRAIL_PROVIDER=bedrock needs BEDROCK_GUARDRAIL_ID")
        provider = BedrockGuardrails(
            settings.bedrock_guardrail_id, settings.bedrock_guardrail_version, settings.aws_region
        )
    return GuardrailPipeline(local, provider)
