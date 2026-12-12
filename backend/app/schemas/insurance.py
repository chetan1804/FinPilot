"""Insurance check (ADR-0025) inputs and outputs. Money out is whole rupees."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.money import InrAmount

PolicyKind = Literal["term", "health", "life", "accident"]
Frequency = Literal["monthly", "quarterly", "half_yearly", "yearly"]


class PolicyIn(BaseModel):
    kind: PolicyKind
    name: str = Field(min_length=1, max_length=120, description="Insurer or plan name.")
    cover: InrAmount = Field(gt=0, description="Sum assured or sum insured.")
    premium: InrAmount = Field(default=Decimal(0), ge=0)
    frequency: Frequency = "yearly"
    next_due: date | None = Field(default=None, description="When the next premium is due.")
    employer: bool = Field(default=False, description="Group cover through your job.")


class PolicyOut(PolicyIn):
    id: uuid.UUID
    yearly_premium: Decimal


class ProfileIn(BaseModel):
    annual_income: InrAmount | None = Field(
        default=None, ge=0, description="Leave empty to use the salary from the Tax page."
    )
    dependents: int = Field(default=0, ge=0, le=20, description="People who rely on your income.")
    income_multiple: int = Field(default=10, ge=1, le=30, description="Years of income to cover.")
    health_target: InrAmount = Field(default=Decimal(1_000_000), gt=0)


class LifeOut(BaseModel):
    status: Literal["covered", "close", "short", "none", "not_needed", "no_income"]
    need: Decimal
    income_part: Decimal = Field(description="income_multiple x annual income.")
    loans: Decimal
    savings: Decimal = Field(description="Bank, FD, PPF, EPF, NPS, stocks and mutual funds.")
    have: Decimal
    gap: Decimal
    share_pct: Decimal | None


class HealthOut(BaseModel):
    status: Literal["covered", "employer_only", "short", "none"]
    target: Decimal
    personal: Decimal
    employer: Decimal
    gap: Decimal


class Suggestion(BaseModel):
    """A premium seen in the bank that matches no policy yet."""

    kind: PolicyKind
    name: str
    premium: Decimal
    last_paid: date
    times: int = Field(description="Payments seen in the last 13 months.")


class InsuranceOut(BaseModel):
    as_of: date
    profile: ProfileIn | None
    income: Decimal | None
    income_source: Literal["entered", "tax_profile", "estimated", "none"]
    policies: list[PolicyOut]
    life: LifeOut
    health: HealthOut
    yearly_premiums: Decimal
    premiums_pct_income: Decimal | None
    suggestions: list[Suggestion]
    notes: list[str]
