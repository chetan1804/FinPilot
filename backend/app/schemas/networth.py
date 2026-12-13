"""Net worth (ADR-0020). Money is in whole rupees so answers can quote it exactly."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.networth.valuation import ASSET_KINDS, LIABILITY_KINDS

AssetKind = Literal[
    "bank", "fd", "ppf", "epf", "nps", "stocks", "gold", "property", "other_asset"
]  # fmt: skip
LiabilityKind = Literal[
    "home_loan", "car_loan", "personal_loan", "education_loan", "credit_card", "other_loan"
]  # fmt: skip


class NetWorthLine(BaseModel):
    id: uuid.UUID | None = Field(description="Item id; None for mutual funds (from the portfolio).")
    side: Literal["asset", "liability"]
    kind: str
    kind_label: str
    name: str
    asset_class: str | None
    value: Decimal = Field(description="Value today.")
    entered: Decimal | None = Field(description="The amount the user gave, on as_of.")
    as_of: date | None
    rate_pct: Decimal | None = None
    emi: Decimal | None = None
    emi_day: int | None = None
    account_id: uuid.UUID | None = None
    method: str
    months_left: int | None = Field(default=None, description="EMIs left, for loans with an EMI.")


class ClassSlice(BaseModel):
    key: str
    label: str
    value: Decimal
    pct: Decimal


class TrendPoint(BaseModel):
    month: str
    assets: Decimal
    liabilities: Decimal
    net_worth: Decimal


class NetWorthStatus(BaseModel):
    as_of: date
    net_worth: Decimal
    assets: Decimal
    liabilities: Decimal
    mutual_funds: Decimal
    change_12m: Decimal | None = Field(description="Change since the snapshot 12 months back.")
    change_12m_pct: Decimal | None
    debt_to_assets_pct: Decimal | None
    monthly_emi: Decimal
    lines: list[NetWorthLine]
    allocation: list[ClassSlice]
    trend: list[TrendPoint]
    notes: list[str]


class NetWorthItemIn(BaseModel):
    side: Literal["asset", "liability"]
    kind: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    amount: Decimal = Field(ge=0, le=Decimal("1e12"), description="Value on as_of.")
    as_of: date | None = Field(default=None, description="Defaults to today.")
    rate_pct: Decimal | None = Field(default=None, ge=0, le=50)
    emi: Decimal | None = Field(default=None, gt=0)
    emi_day: int | None = Field(default=None, ge=1, le=31, description="Day the EMI is debited.")
    account_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _kind_matches_side(self) -> NetWorthItemIn:
        kinds: dict[str, object] = dict(ASSET_KINDS if self.side == "asset" else LIABILITY_KINDS)
        if self.kind not in kinds:
            raise ValueError(f"kind must be one of {', '.join(kinds)} for a {self.side}")
        if self.emi is not None and self.side == "asset":
            raise ValueError("emi applies to liabilities only")
        if self.emi_day is not None and self.emi is None:
            raise ValueError("emi_day needs an emi")
        if self.account_id is not None and self.kind != "bank":
            raise ValueError("only a bank balance can be linked to an account")
        return self
