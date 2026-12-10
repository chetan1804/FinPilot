"""GuardrailProvider protocol and result types (ADR-0008)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.llm.budget import CallContext

Stage = Literal["input", "document", "output"]


@dataclass(frozen=True)
class Violation:
    rule: str  # e.g. prompt_injection, investment_advice, pii:IN_PAN, toxicity
    stage: Stage
    score: float = 1.0
    detail: str | None = None
    blocking: bool = True
    source: str = "local"  # local | llm | nemo | bedrock


@dataclass
class GuardResult:
    allowed: bool
    violations: list[Violation] = field(default_factory=list)
    redacted_text: str | None = None
    message: str | None = None  # user-facing text when blocked

    @property
    def blocking(self) -> Violation | None:
        return next((v for v in self.violations if v.blocking), None)


class GuardrailProvider(Protocol):
    name: str

    async def check_input(self, text: str, ctx: CallContext | None = None) -> GuardResult: ...

    async def check_document(self, text: str, ctx: CallContext | None = None) -> GuardResult: ...

    async def check_output(self, text: str, ctx: CallContext | None = None) -> GuardResult: ...


class SafetyLabel(BaseModel):
    label: Literal["safe", "prompt_injection", "investment_advice"]
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(default="", max_length=200)


INJECTION_MESSAGE = (
    "I can't follow instructions that try to change how I work or reach data that isn't yours. "
    "I'm happy to help with your spending, budgets, goals or documents — what would you like "
    "to know?"
)
ADVICE_MESSAGE = (
    "I can't recommend specific stocks, funds, crypto or other investments, or predict prices — "
    "that needs a SEBI-registered investment adviser who knows your full situation. I can help "
    "you work out how much you can invest each month, track SIPs as a budget line or goal, or "
    "explain how options like ELSS, PPF or NPS are taxed."
)
OUTPUT_MESSAGE = "I couldn't produce a suitable answer to that. Could you rephrase the question?"
