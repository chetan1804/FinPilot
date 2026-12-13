"""Tax saver (ADR-0019): deductions found and entered, 80C progress, old vs new regime.
Money is in whole rupees so answers can quote it exactly (numeric grounding)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Section = Literal["80C", "80CCD1B", "80D_self", "80D_parents", "80TTA", "24B"]


class DeductionItem(BaseModel):
    id: uuid.UUID | None = Field(description="Entry id for a manual item; None if detected.")
    key: str | None = Field(description="Source key for a detected item (to rule it out).")
    section: Section
    label: str
    amount: Decimal
    on: date | None
    source: Literal["bank", "portfolio", "manual"]
    evidence: str | None = None


class SectionStatus(BaseModel):
    section: Section
    label: str
    claimed: Decimal
    limit: Decimal
    allowed: Decimal
    left: Decimal


class RegimeOut(BaseModel):
    regime: Literal["old", "new"]
    gross_income: Decimal
    standard_deduction: Decimal
    deductions: Decimal
    taxable: Decimal
    rebate: Decimal
    cess: Decimal
    tax: Decimal = Field(description="Payable for the year, including 4% cess.")
    marginal_rate_pct: Decimal


class RegimeComparison(BaseModel):
    old: RegimeOut
    new: RegimeOut
    better: Literal["old", "new", "same"]
    saving: Decimal = Field(description="How much less the better regime costs a year.")
    breakeven_deductions: Decimal | None = Field(
        description="Old-regime deductions needed for it to cost the same as the new regime; "
        "None if even the maximum allowed is not enough."
    )


class TaxSaverStatus(BaseModel):
    fy: str
    as_of: date
    days_left: int = Field(description="Days until the financial year ends (31 March).")
    salary: Decimal | None
    salary_source: Literal["entered", "estimated", "none"]
    salary_monthly_credit: Decimal | None = Field(
        description="Average take-home salary credit a month, when NetFinMantra sees one."
    )
    other_income: Decimal = Field(description="Interest credits so far this year.")
    parents_senior: bool
    items: list[DeductionItem]
    excluded: list[DeductionItem]
    sections: list[SectionStatus]
    used_80c: Decimal
    left_80c: Decimal
    comparison: RegimeComparison | None
    notes: list[str]


class TaxProfileIn(BaseModel):
    fy: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    annual_salary: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    parents_senior: bool = False


class TaxEntryIn(BaseModel):
    fy: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    section: Section
    label: str = Field(min_length=1, max_length=160)
    amount: Decimal = Field(gt=0, le=Decimal("10000000"))


class TaxExcludeIn(BaseModel):
    fy: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    key: str = Field(min_length=1, max_length=80)
    label: str = Field(default="ruled out", max_length=160)
