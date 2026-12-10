from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.rag.chunking import SemanticChunker, sentences, split_sections, structural_chunks
from app.rag.parsing import UnsupportedDocumentError, parse_upload
from app.schemas.documents import ReceiptExtraction, ReceiptLine
from app.services.receipts import calibrate, receipt_text

DOC = """---
title: T
---
# Section 80C deductions

Intro paragraph about the deduction. It has two sentences.

## Common eligible items

- EPF contributions
- PPF deposits

## Practical tips

Check EPF first. Keep receipts.
"""


def test_sections_and_structural_chunks_carry_heading_path() -> None:
    sections = split_sections(DOC.split("---\n", 2)[2])
    assert [s.path for s in sections] == [
        ["Section 80C deductions"],
        ["Section 80C deductions", "Common eligible items"],
        ["Section 80C deductions", "Practical tips"],
    ]
    chunks = structural_chunks(DOC)
    assert len(chunks) == 3 and "title: T" not in chunks[0].content
    assert chunks[1].content.startswith("Section 80C deductions > Common eligible items\n- EPF")
    assert [c.ordinal for c in chunks] == [0, 1, 2]


def test_structural_chunks_respect_max_size() -> None:
    long = "# H\n\n" + "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(10))
    chunks = structural_chunks(long, max_chars=500)
    assert len(chunks) > 3 and all(len(c.content) <= 500 + len("H\n") for c in chunks)


def test_sentences_split_lists_and_prose() -> None:
    assert sentences("One. Two is here.\n\n- a\n- b") == ["One.", "Two is here.", "- a", "- b"]


class TopicEmbedder:
    """Sentences about tax vs about food get orthogonal vectors."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] if "tax" in t.lower() else [0.0, 1.0] for t in texts]


async def test_semantic_chunker_breaks_on_topic_shift() -> None:
    tax = " ".join(f"Tax rule number {i} applies to salaried people here." for i in range(6))
    food = " ".join(f"Food delivery order {i} was large this month again." for i in range(6))
    chunker = SemanticChunker(
        TopicEmbedder(), min_chars=100, max_chars=500
    )  # forces semantic split
    chunks = await chunker.chunk(f"# Mixed\n\n{tax} {food}")
    assert len(chunks) == 2
    assert "Food" not in chunks[0].content and "Tax" not in chunks[1].content
    assert await SemanticChunker(None).chunk("# A\n\nshort") == structural_chunks("# A\n\nshort")


def test_parse_text_and_csv_uploads() -> None:
    note = parse_upload("notes.md", None, b"# Rent\nPaid rent to landlord.")
    assert note.doc_type == "note" and note.mime_type == "text/markdown"
    csv = (
        b"Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance\n"
        b"01/10/26,UPI/SWIGGY/1/swiggy@icici,1,01/10/26,450.00,,10000.00\n"
        b"05/10/26,NEFT CR-ACME-SALARY,2,05/10/26,,90000.00,100000.00\n"
        b"07/11/26,UPI/ZOMATO/3/zomato@icici,3,07/11/26,300.00,,99700.00\n"
    )
    statement = parse_upload("hdfc.csv", "text/csv", csv)
    assert statement.doc_type == "statement"
    assert statement.date_from == date(2026, 10, 1) and statement.date_to == date(2026, 11, 7)
    assert "## 2026-10" in statement.text and "Money in ₹90,000.00" in statement.text
    with pytest.raises(UnsupportedDocumentError):
        parse_upload("photo.heic", "image/heic", b"x")


def test_receipt_calibration() -> None:
    good = ReceiptExtraction(
        merchant="Cafe Monsoon",
        merchant_confidence=0.9,
        date=date(2026, 11, 2),
        date_confidence=0.8,
        total=Decimal("315.00"),
        total_confidence=0.6,
        tax=Decimal("15.00"),
        items=[
            ReceiptLine(description="Chai", amount=Decimal("90")),
            ReceiptLine(description="Sandwich", amount=Decimal("210")),
        ],
    )
    draft = calibrate(good, date(2026, 12, 10))
    assert draft.checks == {
        "total_positive": True,
        "total_matches_items": True,
        "date_plausible": True,
        "merchant_named": True,
    }
    assert draft.confidence.total == 0.75 and draft.needs_review == []

    bad = good.model_copy(
        update={"total": Decimal("999.00"), "date": date(2019, 1, 1), "merchant": None}
    )
    draft = calibrate(bad, date(2026, 12, 10))
    assert draft.checks["total_matches_items"] is False and draft.checks["date_plausible"] is False
    assert set(draft.needs_review) == {"merchant", "date", "total"}
    text = receipt_text(calibrate(good, date(2026, 12, 10)))
    assert "Total: ₹315.00" in text and "- Chai: ₹90.00" in text
