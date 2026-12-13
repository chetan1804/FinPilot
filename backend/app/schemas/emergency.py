"""Emergency fund check (ADR-0026)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Tier = Literal["instant", "days", "fd"]


class SourceOut(BaseModel):
    tier: Tier
    name: str
    value: Decimal


class TierOut(BaseModel):
    tier: Tier
    label: str
    value: Decimal


class EmergencyOut(BaseModel):
    as_of: date
    status: Literal["enough", "partial", "low", "no_spending"]
    monthly_expenses: Decimal = Field(description="Average monthly spending, without EMIs.")
    monthly_emis: Decimal = Field(description="Loan EMIs from net worth.")
    monthly_need: Decimal
    target_months: int
    target_source: Literal["default", "dependents", "chosen"]
    target: Decimal
    have: Decimal = Field(description="Money reachable within a few days.")
    months_covered: Decimal | None
    gap: Decimal
    surplus: Decimal
    tiers: list[TierOut]
    sources: list[SourceOut]
    not_counted: Decimal = Field(
        description="Savings left out: equity, stocks, gold, PPF, EPF, NPS and goal-linked funds."
    )
    notes: list[str]
