"""Adapter: the guardrail pipeline as the agent graph's `Guard`."""

from __future__ import annotations

from app.agents.deps import AgentDeps, GuardVerdict
from app.guardrails.base import GuardResult
from app.guardrails.pipeline import GuardrailPipeline


class PipelineGuard:
    def __init__(self, pipeline: GuardrailPipeline) -> None:
        self.pipeline = pipeline

    async def check_input(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return _verdict(await self.pipeline.screen_input(text, deps.call_ctx("guardrails")), text)

    async def classify_input(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return _verdict(await self.pipeline.classify_input(text, deps.call_ctx("guardrails")), text)

    async def check_output(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return _verdict(await self.pipeline.check_output(text, deps.call_ctx("guardrails")), text)


def _verdict(result: GuardResult, text: str) -> GuardVerdict:
    blocking = result.blocking
    return GuardVerdict(
        allowed=result.allowed,
        reason=blocking.detail if blocking else None,
        rule=blocking.rule if blocking else None,
        message=result.message,
        text=result.redacted_text if result.redacted_text is not None else text,
    )
