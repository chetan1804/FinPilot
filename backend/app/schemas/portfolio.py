"""Mutual fund portfolio outputs (ADR-0017). Money is rounded to whole rupees and rates to two
decimals so the agent's answers can quote them exactly (numeric grounding)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class SipOut(BaseModel):
    isin: str
    scheme_name: str
    amount: Decimal = Field(description="Typical monthly instalment, rupees.")
    day_of_month: int
    start: date
    last: date
    instalments: int
    active: bool = Field(description="An instalment was seen in the last 40 days.")


class HoldingOut(BaseModel):
    isin: str
    scheme_name: str
    amc: str | None
    category: str | None
    asset_class: str
    plan: str | None
    folios: list[str]
    units: Decimal
    nav: Decimal | None
    nav_date: date | None
    current_value: Decimal
    invested: Decimal = Field(description="Cost of the units still held (FIFO).")
    unrealised_gain: Decimal
    unrealised_gain_pct: Decimal | None
    realised_gain: Decimal = Field(description="Gain booked on units already sold.")
    xirr_pct: Decimal | None = Field(description="Annualised return including past sales.")
    day_change: Decimal | None = Field(description="Value change since the previous NAV.")
    avg_holding_days: int
    weight_pct: Decimal = Field(description="Share of the portfolio's current value.")
    sip: SipOut | None


class AllocationSlice(BaseModel):
    key: str
    value: Decimal
    pct: Decimal


class PortfolioSummary(BaseModel):
    as_of: date | None = Field(description="Latest NAV date used for valuation.")
    current_value: Decimal
    invested: Decimal
    unrealised_gain: Decimal
    unrealised_gain_pct: Decimal | None
    realised_gain: Decimal
    xirr_pct: Decimal | None
    day_change: Decimal | None
    day_change_pct: Decimal | None
    holdings_count: int
    allocation_by_asset: list[AllocationSlice]
    allocation_by_amc: list[AllocationSlice]
    holdings: list[HoldingOut]
    sips: list[SipOut]
    monthly_sip_total: Decimal = Field(description="Sum of active SIP instalments.")
    stale_navs: list[str] = Field(description="Schemes valued with a NAV older than 7 days.")
    notes: list[str]


class PortfolioPoint(BaseModel):
    month: str
    invested: Decimal = Field(description="Money paid in minus money taken out, to this date.")
    value: Decimal


class PortfolioHistory(BaseModel):
    points: list[PortfolioPoint]


class MfTxnOut(BaseModel):
    txn_date: date
    txn_type: str
    folio: str
    amount: Decimal
    units: Decimal
    nav: Decimal


class HoldingDetail(BaseModel):
    holding: HoldingOut
    transactions: list[MfTxnOut]
    history: list[PortfolioPoint]


class MfImportSummary(BaseModel):
    kind: Literal["cas", "csv"]
    rows_total: int
    rows_imported: int
    rows_duplicate: int
    rows_invalid: int
    schemes_added: int
    errors: list[dict[str, object]]
