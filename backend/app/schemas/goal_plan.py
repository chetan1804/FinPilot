"""Goal planner outputs (ADR-0022). Money is whole rupees and rates are one or two decimals, so
the agent can quote them exactly (numeric grounding)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.core.money import InrAmount, Money

GoalStatus = Literal["reached", "on_track", "close", "behind", "overdue", "no_date"]


class GoalPlanIn(BaseModel):
    """Change a goal's plan. Fields left out stay as they are."""

    target_amount: Money | None = Field(default=None, gt=0, description="In today's money.")
    target_date: date | None = None
    saved_amount: Money | None = Field(default=None, ge=0)
    inflation_pct: Decimal | None = Field(default=None, ge=0, le=15)
    expected_return_pct: Decimal | None = Field(default=None, ge=0, le=30)
    step_up_pct: Decimal | None = Field(default=None, ge=0, le=50)
    isins: list[str] | None = Field(
        default=None, max_length=20, description="Funds set aside for this goal (replaces)."
    )


class LinkedFund(BaseModel):
    isin: str
    scheme_name: str
    value: Decimal
    monthly_sip: Decimal


class GoalPlanOut(BaseModel):
    id: uuid.UUID
    name: str
    target_amount: Decimal = Field(description="Target in today's money.")
    target_date: date | None
    saved_amount: Decimal = Field(description="Saved outside linked funds.")
    funds_value: Decimal
    corpus: Decimal = Field(description="Saved amount plus linked funds' value.")
    monthly_sip: Decimal = Field(description="Active SIPs into the linked funds.")
    inflation_pct: Decimal
    expected_return_pct: Decimal
    step_up_pct: Decimal
    months_left: int | None
    target_future: Decimal = Field(description="Target grown with inflation to the date.")
    projected: Decimal = Field(description="Corpus plus current SIP at the date.")
    required_sip: Decimal | None = Field(description="First-year monthly SIP the goal needs.")
    extra_sip: Decimal | None = Field(description="Required SIP minus current SIP, if more.")
    progress_pct: Decimal = Field(description="Projected value as a share of the target.")
    funded_pct: Decimal = Field(description="Corpus as a share of today's target.")
    status: GoalStatus
    reach_date: date | None = Field(description="When the current SIP gets there, if within 40y.")
    linked_funds: list[LinkedFund]


class UnlinkedSip(BaseModel):
    isin: str
    scheme_name: str
    amount: Decimal


class GoalPlanner(BaseModel):
    as_of: date
    goals: list[GoalPlanOut]
    total_required_sip: Decimal
    total_current_sip: Decimal
    total_extra_sip: Decimal
    unlinked_sips: list[UnlinkedSip] = Field(description="Active SIPs not linked to any goal.")
    unlinked_value: Decimal = Field(description="Fund value not set aside for any goal.")
    notes: list[str]


class SipCalcIn(BaseModel):
    target_amount: InrAmount = Field(gt=0, description="What the goal costs in today's money.")
    years: int | None = Field(default=None, ge=1, le=40)
    target_date: date | None = None
    current_savings: InrAmount = Field(default=Decimal(0), ge=0, description="Already saved.")
    inflation_pct: Decimal = Field(default=Decimal(6), ge=0, le=15)
    expected_return_pct: Decimal = Field(default=Decimal(12), ge=0, le=30)
    step_up_pct: Decimal = Field(default=Decimal(0), ge=0, le=50)

    @model_validator(mode="after")
    def _horizon(self) -> Self:
        if (self.years is None) == (self.target_date is None):
            raise ValueError("give either years or target_date")
        return self


class SipCalcOut(BaseModel):
    months: int
    target_today: Decimal
    target_future: Decimal
    current_savings: Decimal
    required_sip: Decimal = Field(description="First-year monthly SIP.")
    required_sip_no_step_up: Decimal
    last_year_sip: Decimal = Field(description="Monthly SIP in the final year after step-ups.")
    total_invested: Decimal
    inflation_pct: Decimal
    expected_return_pct: Decimal
    step_up_pct: Decimal
    disclaimer: str
