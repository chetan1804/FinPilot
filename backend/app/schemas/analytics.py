"""Typed outputs of the analytics/insights services. These are also the tool outputs the agent
sees, so every number in an answer can be traced to a field here."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

GroupBy = Literal["category", "merchant", "month", "account"]


class Period(BaseModel):
    start: date
    end: date

    @property
    def label(self) -> str:
        return f"{self.start.isoformat()} to {self.end.isoformat()}"


class GroupTotal(BaseModel):
    key: str
    total: Decimal
    count: int
    share_pct: Decimal


class SpendingSummary(BaseModel):
    period: Period
    group_by: GroupBy
    direction: Literal["debit", "credit"]
    total: Decimal
    transaction_count: int
    months_in_period: int
    monthly_average: Decimal
    groups: list[GroupTotal]
    filters: dict[str, str] = Field(default_factory=dict)
    top_transaction_ids: list[uuid.UUID] = Field(default_factory=list)


class GroupDelta(BaseModel):
    key: str
    total_a: Decimal
    total_b: Decimal
    delta: Decimal
    delta_pct: Decimal | None


class PeriodComparison(BaseModel):
    period_a: Period
    period_b: Period
    group_by: GroupBy
    total_a: Decimal
    total_b: Decimal
    delta: Decimal
    delta_pct: Decimal | None
    groups: list[GroupDelta]
    filters: dict[str, str] = Field(default_factory=dict)


class TxnBrief(BaseModel):
    id: uuid.UUID
    posted_at: date
    amount: Decimal
    merchant: str | None
    description: str
    category: str | None


class MonthExplanation(BaseModel):
    month: date
    total: Decimal
    baseline_months: list[date]
    baseline_average: Decimal
    delta: Decimal
    delta_pct: Decimal | None
    category_deltas: list[GroupDelta]
    largest_transactions: list[TxnBrief]


class BudgetStatus(BaseModel):
    budget_id: uuid.UUID
    category: str
    period: str
    limit: Decimal
    spent: Decimal
    remaining: Decimal
    used_pct: Decimal
    projected: Decimal | None = None
    projected_over: Decimal | None = None
    period_start: date
    period_end: date


class SubscriptionOut(BaseModel):
    merchant: str
    category: str | None
    cadence: str
    amount: Decimal
    monthly_cost: Decimal
    active: bool
    last_charged: date
    next_expected: date
    occurrences: int
    price_changes: list[dict[str, str]] = Field(default_factory=list)
    transaction_ids: list[uuid.UUID] = Field(default_factory=list)


class SubscriptionReport(BaseModel):
    as_of: date
    subscriptions: list[SubscriptionOut]
    total_monthly_cost: Decimal
    recurring_bills_not_subscriptions: list[SubscriptionOut] = Field(default_factory=list)


class AnomalyOut(BaseModel):
    kind: str
    posted_at: date
    merchant: str
    category: str | None
    amount: Decimal
    baseline: Decimal | None
    score: float
    reason: str
    transaction_ids: list[uuid.UUID]


class AnomalyReport(BaseModel):
    since: date | None
    anomalies: list[AnomalyOut]


class ForecastOut(BaseModel):
    month: date
    as_of: date
    category: str | None
    spent_to_date: Decimal
    projected_total: Decimal
    low: Decimal
    high: Decimal
    method: str
    budget: Decimal | None
    projected_over_budget: Decimal | None
    history_months: int
