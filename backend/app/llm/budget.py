"""Per-request limits on LLM usage (ADR-0001 hard limits)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal


class BudgetExceededError(Exception):
    def __init__(self, what: str, used: float, limit: float) -> None:
        super().__init__(f"{what} budget exceeded ({used:g} > {limit:g})")
        self.what = what


@dataclass
class RequestBudget:
    max_tokens: int = 60_000
    max_cost_usd: Decimal = Decimal("0.25")
    max_llm_calls: int = 30
    tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    llm_calls: int = 0

    def check(self) -> None:
        if self.tokens > self.max_tokens:
            raise BudgetExceededError("token", self.tokens, self.max_tokens)
        if self.cost_usd > self.max_cost_usd:
            raise BudgetExceededError("cost", float(self.cost_usd), float(self.max_cost_usd))
        if self.llm_calls >= self.max_llm_calls:
            raise BudgetExceededError("LLM call", self.llm_calls, self.max_llm_calls)

    def add(self, tokens: int, cost: Decimal) -> None:
        self.tokens += tokens
        self.cost_usd += cost
        self.llm_calls += 1


@dataclass
class CallContext:
    """Who/what an LLM call is for: used for cost attribution, tracing and budgets."""

    user_id: uuid.UUID | None = None
    thread_id: str | None = None
    request_id: str | None = None
    agent: str | None = None
    budget: RequestBudget | None = None
    tags: dict[str, str] = field(default_factory=dict)

    def child(self, agent: str) -> CallContext:
        return CallContext(
            self.user_id, self.thread_id, self.request_id, agent, self.budget, dict(self.tags)
        )
