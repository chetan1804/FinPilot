"""Portfolio health check (ADR-0021). Money in whole rupees for numeric grounding."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class Finding(BaseModel):
    kind: Literal["regular_plan", "overlap", "concentration", "same_category", "clean"]
    severity: Literal["warn", "info", "good"]
    title: str
    detail: str
    amount: Decimal | None = None


class DirectSavingOut(BaseModel):
    scheme_name: str
    direct_scheme_name: str
    value: Decimal
    regular_ter_pct: Decimal
    direct_ter_pct: Decimal
    cost_per_year: Decimal = Field(description="Extra expense a year on today's value.")
    horizon_years: int
    assumed_return_pct: Decimal
    horizon_difference: Decimal = Field(
        description="Extra value in the direct plan after the horizon."
    )


class OverlapOut(BaseModel):
    fund_a: str
    fund_b: str
    pct: Decimal
    common: int


class ExposureOut(BaseModel):
    holding: str
    sector: str | None
    value: Decimal
    pct: Decimal = Field(description="% of the value of the equity funds with holdings.")
    funds: int


class SectorOut(BaseModel):
    sector: str
    value: Decimal
    pct: Decimal


class FundCost(BaseModel):
    scheme_name: str
    plan: str | None
    value: Decimal
    expense_ratio_pct: Decimal | None
    cost_per_year: Decimal | None


class PortfolioHealth(BaseModel):
    as_of: date
    funds_count: int
    value: Decimal
    weighted_ter_pct: Decimal | None
    ter_coverage_pct: Decimal
    annual_cost: Decimal | None = Field(description="Value x expense ratio, a year.")
    regular_extra_per_year: Decimal
    holdings_coverage_pct: Decimal
    findings: list[Finding]
    direct_savings: list[DirectSavingOut]
    overlaps: list[OverlapOut]
    top_exposures: list[ExposureOut]
    sectors: list[SectorOut]
    costs: list[FundCost]
    notes: list[str]
