"""Upcoming payments outputs (ADR-0024). Money is whole rupees for numeric grounding."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

DueKind = Literal["sip", "emi", "bill", "subscription", "insurance", "tax"]


class DueOut(BaseModel):
    date: date
    kind: DueKind
    name: str
    amount: Decimal | None = Field(description="None for dates without a fixed amount (tax).")
    source: str
    status: Literal["upcoming", "not_imported"] = Field(
        description="not_imported: expected after your last imported transaction, before today."
    )
    detail: str | None = None


class KindTotal(BaseModel):
    kind: DueKind
    label: str
    total: Decimal
    count: int


class WeekTotal(BaseModel):
    start: date
    total: Decimal
    count: int


class UpcomingOut(BaseModel):
    as_of: date
    days: int
    data_through: date | None = Field(description="Last imported transaction.")
    items: list[DueOut]
    due_7d: Decimal
    due_window: Decimal = Field(description="Upcoming in the whole window (not 'not_imported').")
    not_imported_total: Decimal
    by_kind: list[KindTotal]
    weeks: list[WeekTotal]
    bank_balance: Decimal | None = Field(description="Bank balances from net worth, if any.")
    after_window: Decimal | None = Field(description="Bank balance minus what is due.")
    low_balance: bool
    notes: list[str]
