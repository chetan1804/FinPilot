from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class ReceiptLine(BaseModel):
    description: str
    amount: Decimal | None = None


class ReceiptExtraction(BaseModel):
    """What the vision model returns (self-reported confidences)."""

    merchant: str | None = None
    merchant_confidence: float = Field(default=0.0, ge=0, le=1)
    date: dt.date | None = None
    date_confidence: float = Field(default=0.0, ge=0, le=1)
    total: Decimal | None = None
    total_confidence: float = Field(default=0.0, ge=0, le=1)
    currency: str = "INR"
    tax: Decimal | None = None
    payment_method: str | None = None
    items: list[ReceiptLine] = Field(default_factory=list, max_length=40)
    category_guess: str | None = None


class FieldConfidence(BaseModel):
    merchant: float
    date: float
    total: float


class ReceiptDraft(BaseModel):
    """A transaction draft built from a receipt, with calibrated field-level confidence."""

    merchant: str | None
    posted_at: dt.date | None
    amount: Decimal | None
    currency: str
    tax: Decimal | None
    category: str | None
    payment_method: str | None
    items: list[ReceiptLine]
    confidence: FieldConfidence
    needs_review: list[str]
    checks: dict[str, bool]


class ReceiptOut(BaseModel):
    document_id: uuid.UUID
    created: bool
    draft: ReceiptDraft
    model: str | None = None


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    doc_type: str
    status: str
    date_from: dt.date | None
    date_to: dt.date | None
    created_at: dt.datetime
    flagged_injection: bool
    meta: dict[str, Any] = Field(default_factory=dict)


class DocumentIngestOut(BaseModel):
    document_id: uuid.UUID
    created: bool
    chunks: int
    embedded: bool
    flagged_injection: bool
    doc_type: str
