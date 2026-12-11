"""What-if simulator outputs (ADR-0016). Every assumption is echoed back so the answer can cite
it, and so the numbers in an answer stay traceable to a tool result (numeric grounding)."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class NetWorthPoint(BaseModel):
    year: int
    prepay: Decimal = Field(description="Investments minus loan balance if the lump sum prepays.")
    invest: Decimal = Field(
        description="Investments minus loan balance if the lump sum is invested."
    )


class PrepayAssumptions(BaseModel):
    loan_outstanding: Decimal
    loan_rate_pct: Decimal
    remaining_months: int
    current_emi: Decimal
    lump_sum: Decimal
    expected_return_pct: Decimal
    inflation_pct: Decimal
    years: int
    mode: Literal["reduce_tenure", "reduce_emi"]
    notes: list[str]


class PrepayVsInvest(BaseModel):
    kind: Literal["prepay_vs_invest"] = "prepay_vs_invest"
    assumptions: PrepayAssumptions
    new_emi: Decimal = Field(description="EMI after prepaying (unchanged when reducing tenure).")
    remaining_months_after_prepay: int
    months_saved: int
    interest_saved: Decimal = Field(description="Interest avoided over the rest of the loan.")
    net_worth_prepay: Decimal = Field(description="Net worth at the horizon if prepaying.")
    net_worth_invest: Decimal = Field(description="Net worth at the horizon if investing.")
    difference: Decimal = Field(description="Absolute gap between the two at the horizon.")
    ahead_at_assumed_return: Literal["prepay", "invest", "equal"]
    breakeven_return_pct: Decimal | None = Field(
        description="Return at which both end equal: investing finishes ahead only above it."
    )
    net_worth_prepay_today_money: Decimal
    net_worth_invest_today_money: Decimal
    loan_closed_in_month_if_prepay: int | None
    loan_closed_in_month_if_invest: int | None
    yearly: list[NetWorthPoint]
    disclaimer: str


class SipPoint(BaseModel):
    year: int
    invested: Decimal
    value: Decimal


class SipAssumptions(BaseModel):
    monthly_amount: Decimal
    initial_lump_sum: Decimal
    expected_return_pct: Decimal
    annual_step_up_pct: Decimal
    inflation_pct: Decimal
    years: int
    notes: list[str]


class SipProjection(BaseModel):
    kind: Literal["sip"] = "sip"
    assumptions: SipAssumptions
    total_invested: Decimal
    final_value: Decimal
    gains: Decimal
    final_value_today_money: Decimal
    yearly: list[SipPoint]
    disclaimer: str


class CashFlowMonth(BaseModel):
    month: str
    income: Decimal
    spending: Decimal
    surplus: Decimal


class CashFlow(BaseModel):
    months: list[CashFlowMonth]
    average_income: Decimal
    average_spending: Decimal
    average_surplus: Decimal
    note: str
