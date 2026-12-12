"""Retirement planner inputs and outputs (ADR-0023). Money is whole rupees so the agent can quote
figures exactly (numeric grounding)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.core.money import InrAmount

RetirementStatus = Literal["reached", "on_track", "close", "behind", "retired", "not_set_up"]


class RetirementPlanIn(BaseModel):
    birth_year: int = Field(ge=1920, le=2015)
    retire_age: int = Field(default=60, ge=30, le=80)
    life_expectancy: int = Field(default=85, ge=31, le=105)
    monthly_expenses: InrAmount | None = Field(
        default=None, ge=0, description="Today's monthly living costs; empty: from your spending."
    )
    inflation_pct: Decimal = Field(default=Decimal(6), ge=0, le=15)
    pre_return_pct: Decimal = Field(default=Decimal(12), ge=0, le=30)
    post_return_pct: Decimal = Field(default=Decimal(7), ge=0, le=20)
    step_up_pct: Decimal = Field(default=Decimal(0), ge=0, le=50)
    monthly_contribution: InrAmount = Field(
        default=Decimal(0), ge=0, description="Monthly EPF/NPS or other contributions."
    )
    isins: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _ages(self) -> Self:
        if self.life_expectancy <= self.retire_age:
            raise ValueError("life_expectancy must be above retire_age")
        return self


class RetirementSource(BaseModel):
    kind: Literal["epf", "ppf", "nps", "fund"]
    name: str
    value: Decimal
    rate_pct: Decimal = Field(description="Growth assumed until retirement.")


class AgeOption(BaseModel):
    retire_age: int
    corpus_needed: Decimal
    projected: Decimal
    required_sip: Decimal
    status: RetirementStatus


class RetirementStatusOut(BaseModel):
    as_of: date
    status: RetirementStatus
    age: int | None
    retire_age: int | None
    life_expectancy: int | None
    years_to_retire: int | None
    monthly_expenses: Decimal | None = Field(description="Today's money.")
    expenses_source: Literal["entered", "spending", "none"]
    expenses_at_retirement: Decimal | None = Field(description="Monthly, at retirement.")
    corpus_needed: Decimal | None
    corpus_today: Decimal
    corpus_future: Decimal | None = Field(description="Today's savings grown to retirement.")
    monthly_sip: Decimal = Field(description="Active SIPs into retirement funds + contributions.")
    projected: Decimal | None
    required_sip: Decimal | None
    extra_sip: Decimal | None
    progress_pct: Decimal | None
    lasts_until_age: Decimal | None = Field(description="Age the projected corpus lasts to.")
    inflation_pct: Decimal | None
    pre_return_pct: Decimal | None
    post_return_pct: Decimal | None
    step_up_pct: Decimal | None
    sources: list[RetirementSource]
    options: list[AgeOption] = Field(description="Retiring a few years earlier or later.")
    plan: RetirementPlanIn | None
    notes: list[str]
