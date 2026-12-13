"""Family view (ADR-0026): read-only summaries shared between NetFinMantra users."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field


class ShareIn(BaseModel):
    email: EmailStr = Field(description="The NetFinMantra user to share your summary with.")


class ShareOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    since: date


class MemberSummary(BaseModel):
    name: str
    is_me: bool
    share_id: uuid.UUID | None = Field(description="The share that shows this person to you.")
    net_worth: Decimal
    assets: Decimal
    liabilities: Decimal
    funds_value: Decimal
    funds_invested: Decimal
    funds_gain: Decimal
    xirr_pct: Decimal | None
    monthly_emis: Decimal
    emergency_months: Decimal | None
    emergency_status: str


class FamilyTotals(BaseModel):
    net_worth: Decimal
    assets: Decimal
    liabilities: Decimal
    funds_value: Decimal
    monthly_emis: Decimal


class FamilyOut(BaseModel):
    as_of: date
    members: list[MemberSummary]
    combined: FamilyTotals
    shared_with_me: list[ShareOut]
    i_share_with: list[ShareOut]
    notes: list[str]
