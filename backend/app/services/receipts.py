"""Receipt/invoice extraction with a vision model (document agent, brief §3.1).

The model's self-reported confidences are calibrated with deterministic checks (does the total
match the line items plus tax, is the date plausible, is the merchant non-trivial). Fields
below REVIEW_THRESHOLD are listed in ``needs_review`` so the UI asks the user before anything
is written: turning a receipt into a transaction always goes through the HITL
``add_transaction`` proposal.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError
from app.core.money import format_inr
from app.db.models import Document
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway
from app.prompts import render_prompt
from app.rag.ingest import IngestService
from app.schemas.documents import FieldConfidence, ReceiptDraft, ReceiptExtraction, ReceiptOut

REVIEW_THRESHOLD = 0.7
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
MAX_IMAGE_BYTES = 6 * 1024 * 1024


def calibrate(x: ReceiptExtraction, as_of: date) -> ReceiptDraft:
    checks: dict[str, bool] = {}
    conf = {
        "merchant": x.merchant_confidence if x.merchant else 0.0,
        "date": x.date_confidence if x.date else 0.0,
        "total": x.total_confidence if x.total is not None else 0.0,
    }
    if x.total is not None:
        checks["total_positive"] = x.total > 0
        item_sum = sum((i.amount for i in x.items if i.amount is not None), Decimal(0))
        if item_sum > 0:
            tolerance = max(Decimal("1.00"), x.total * Decimal("0.01"))
            matches = any(
                abs(x.total - s) <= tolerance for s in (item_sum, item_sum + (x.tax or Decimal(0)))
            )
            checks["total_matches_items"] = matches
            conf["total"] = min(1.0, conf["total"] + 0.15) if matches else conf["total"] * 0.6
        if not checks["total_positive"]:
            conf["total"] = 0.0
    if x.date is not None:
        plausible = as_of - timedelta(days=730) <= x.date <= as_of + timedelta(days=1)
        checks["date_plausible"] = plausible
        if not plausible:
            conf["date"] *= 0.3
    if x.merchant is not None:
        checks["merchant_named"] = len(x.merchant.strip()) >= 3
        if not checks["merchant_named"]:
            conf["merchant"] *= 0.5
    confidence = FieldConfidence(**{k: round(v, 2) for k, v in conf.items()})
    return ReceiptDraft(
        merchant=x.merchant.strip() if x.merchant else None,
        posted_at=x.date,
        amount=x.total,
        currency=(x.currency or "INR").upper()[:3],
        tax=x.tax,
        category=x.category_guess,
        payment_method=x.payment_method,
        items=x.items,
        confidence=confidence,
        needs_review=[k for k, v in conf.items() if v < REVIEW_THRESHOLD],
        checks=checks,
    )


def receipt_text(d: ReceiptDraft) -> str:
    lines = [
        f"# Receipt: {d.merchant or 'unknown merchant'}",
        f"Date: {d.posted_at.isoformat() if d.posted_at else 'unknown'}",
        f"Total: {format_inr(d.amount) if d.amount is not None else 'unknown'}",
    ]
    if d.tax is not None:
        lines.append(f"Tax: {format_inr(d.tax)}")
    if d.category:
        lines.append(f"Category: {d.category}")
    lines += [
        f"- {i.description}: {format_inr(i.amount) if i.amount is not None else ''}"
        for i in d.items
    ]
    return "\n".join(lines)


class ReceiptService:
    def __init__(self, gateway: LLMGateway, ingest: IngestService) -> None:
        self.gateway = gateway
        self.ingest = ingest

    async def extract(
        self, image: bytes, mime: str, categories: list[str], ctx: CallContext | None = None
    ) -> ReceiptDraft:
        data_url = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
        prompt = render_prompt(
            "document/extract_receipt", categories=categories, today=today().isoformat()
        )
        extraction = await self.gateway.structured(
            "extraction_vision",
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            ReceiptExtraction,
            ctx=ctx,
            temperature=0.0,
        )
        return calibrate(extraction, today())

    async def process(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        image: bytes,
        mime: str,
        categories: list[str],
        filename: str | None = None,
        ctx: CallContext | None = None,
    ) -> ReceiptOut:
        digest = hashlib.sha256(image).hexdigest()
        existing = await session.scalar(
            select(Document).where(
                Document.user_id == user_id,
                Document.doc_type == "receipt",
                Document.meta["image_sha256"].astext == digest,
            )
        )
        if existing is not None:
            return ReceiptOut(
                document_id=existing.id,
                created=False,
                draft=ReceiptDraft.model_validate(existing.meta["draft"]),
            )
        draft = await self.extract(image, mime, categories, ctx)
        title = f"Receipt {draft.merchant or ''} {draft.posted_at or ''}".strip()
        result = await self.ingest.ingest(
            session,
            user_id=user_id,
            title=title,
            doc_type="receipt",
            text=receipt_text(draft),
            source_uri=filename,
            mime_type=mime,
            date_from=draft.posted_at,
            date_to=draft.posted_at,
            meta={"image_sha256": digest, "draft": draft.model_dump(mode="json")},
        )
        return ReceiptOut(document_id=result.document_id, created=result.created, draft=draft)

    @staticmethod
    async def get_draft(
        session: AsyncSession, user_id: uuid.UUID, document_id: uuid.UUID
    ) -> ReceiptDraft:
        doc = await session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.user_id == user_id,
                Document.doc_type == "receipt",
            )
        )
        if doc is None or "draft" not in (doc.meta or {}):
            raise NotFoundError("receipt not found")
        return ReceiptDraft.model_validate(doc.meta["draft"])
