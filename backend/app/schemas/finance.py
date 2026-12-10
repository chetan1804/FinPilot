from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.money import Money
from app.db.models import CategoryKind, CategorySource, TxnSource


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    institution: str | None = Field(default=None, max_length=120)
    account_type: Literal["savings", "current", "credit_card", "wallet", "cash"] = "savings"
    currency: str = Field(default="INR", min_length=3, max_length=3)

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"name": "HDFC Savings", "institution": "HDFC Bank", "currency": "INR"}]
        }
    )

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    institution: str | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    institution: str | None
    account_type: str
    currency: str


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: CategoryKind = CategoryKind.EXPENSE
    parent_id: uuid.UUID | None = None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: CategoryKind
    parent_id: uuid.UUID | None
    is_system: bool = False


class TransactionCreate(BaseModel):
    account_id: uuid.UUID
    posted_at: date
    amount: Money = Field(description="Signed: negative = spend, positive = income")
    description: str = Field(min_length=1, max_length=500)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    category_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "account_id": "7c0e2a4e-1111-4b8e-9a51-0f9a2d3c4b5a",
                    "posted_at": "2026-11-03",
                    "amount": "-450.00",
                    "description": "SWIGGY ORDER 12345",
                }
            ]
        }
    )

    @field_validator("amount")
    @classmethod
    def _nonzero(cls, v: Decimal) -> Decimal:
        if v == 0:
            raise ValueError("amount must be non-zero")
        return v


class TransactionUpdate(BaseModel):
    category_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)
    description: str | None = Field(default=None, min_length=1, max_length=500)


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    posted_at: date
    amount: Decimal
    currency: str
    description_raw: str
    merchant_norm: str | None
    category_id: uuid.UUID | None
    category_name: str | None = None
    category_source: CategorySource
    category_confidence: float | None
    source: TxnSource
    notes: str | None


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    limit: int
    offset: int


class TransactionFilter(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    category_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    merchant: str | None = Field(default=None, max_length=160)
    search: str | None = Field(default=None, max_length=160)
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    direction: Literal["debit", "credit"] | None = None
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class BudgetCreate(BaseModel):
    category_id: uuid.UUID | None = Field(default=None, description="None = overall budget")
    amount: Money = Field(gt=0)
    period: Literal["monthly", "weekly", "yearly"] = "monthly"
    starts_on: date


class BudgetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category_id: uuid.UUID | None
    amount: Decimal
    period: str
    starts_on: date


class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Money = Field(gt=0)
    saved_amount: Money = Decimal("0")
    target_date: date | None = None


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    target_amount: Decimal
    saved_amount: Decimal
    target_date: date | None
