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


# ------------------------------------------------------------------ capital gains (ADR-0018)

TaxClass = Literal["equity", "debt", "other"]


class RealisedGainOut(BaseModel):
    isin: str
    scheme_name: str
    tax_class: TaxClass
    bought_on: date | None = Field(description="None: no purchase on record for these units.")
    sold_on: date
    units: Decimal
    cost: Decimal
    proceeds: Decimal
    gain: Decimal
    term: Literal["short", "long"]
    rate: str = Field(description='Tax rate, e.g. "12.5%", or "slab".')


class TaxableBucket(BaseModel):
    term: Literal["short", "long"]
    group: Literal["equity", "non_equity"]
    rate: str
    amount: Decimal = Field(description="Taxable after set-off and the LTCG exemption, rupees.")


class Schedule112ARow(BaseModel):
    """One line of ITR Schedule 112A: a fund's long-term equity sales in the year."""

    isin: str
    scheme_name: str
    units: Decimal
    sale_value: Decimal
    actual_cost: Decimal
    fmv_2018: Decimal | None = Field(description="Value on 31 Jan 2018, for units bought before.")
    cost: Decimal = Field(description="Cost of acquisition after grandfathering.")
    gain: Decimal


class ItrPeriod(BaseModel):
    """Gains by when they arose, as Schedule CG asks (net within each kind, before set-off)."""

    label: str
    stcg_equity: Decimal = Field(description="Section 111A.")
    ltcg_equity: Decimal = Field(description="Section 112A.")
    stcg_slab: Decimal
    ltcg_other: Decimal = Field(description="Section 112.")


class CapitalGainsReport(BaseModel):
    fy: str = Field(description="Financial year, e.g. 2025-26.")
    slab_rate_pct: Decimal
    stcg_equity: Decimal
    ltcg_equity: Decimal
    stcg_slab: Decimal = Field(description="Short-term gains on non-equity funds (slab rate).")
    ltcg_other: Decimal = Field(description="Long-term gains on non-equity funds.")
    st_losses: Decimal
    lt_losses: Decimal
    ltcg_exemption: Decimal
    exemption_used: Decimal
    exemption_left: Decimal
    taxable: list[TaxableBucket]
    estimated_tax: Decimal = Field(description="Before surcharge and cess.")
    realised: list[RealisedGainOut]
    schedule_112a: list[Schedule112ARow] = Field(default_factory=list)
    periods: list[ItrPeriod] = Field(default_factory=list)
    available_years: list[str]
    notes: list[str]


class UnrealisedFund(BaseModel):
    isin: str
    scheme_name: str
    tax_class: TaxClass
    value: Decimal
    lt_value: Decimal
    lt_gain: Decimal
    st_value: Decimal
    st_gain: Decimal
    locked_value: Decimal = Field(description="ELSS units still in their 3-year lock-in.")
    unlocks_on: date | None = Field(description="When the next locked ELSS units unlock.")
    next_long_term_on: date | None = Field(
        description="When the next short-term units turn long term; None if never or none left."
    )
    next_long_term_gain: Decimal | None


class HarvestStepOut(BaseModel):
    isin: str
    scheme_name: str
    units: Decimal
    amount: Decimal = Field(description="Sale value at the latest NAV, rupees.")
    gain: Decimal = Field(description="Long-term gain this sale books, rupees.")


class HarvestPlan(BaseModel):
    fy: str
    as_of: date
    ltcg_exemption: Decimal
    realised_ltcg: Decimal = Field(description="Long-term equity gain already booked this FY.")
    room: Decimal = Field(description="Exemption still unused, rupees.")
    steps: list[HarvestStepOut]
    total_gain: Decimal
    tax_avoided: Decimal = Field(
        description="12.5% of the gain booked: tax it would cost if realised in a later year "
        "with no exemption left."
    )
    unrealised: list[UnrealisedFund]
    notes: list[str]
