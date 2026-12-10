"""Turn uploaded files into text for ingestion: markdown/plain text, PDF, bank-statement CSV."""

from __future__ import annotations

import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.core.money import format_inr
from app.ingest.bank_csv import parse_csv

TEXT_TYPES = {"text/plain", "text/markdown", "text/x-markdown"}
PDF_TYPES = {"application/pdf"}
CSV_TYPES = {"text/csv", "application/vnd.ms-excel", "application/csv"}
MAX_PDF_PAGES = 60


class UnsupportedDocumentError(ValueError):
    pass


@dataclass
class ParsedDocument:
    text: str
    doc_type: str
    mime_type: str
    date_from: date | None = None
    date_to: date | None = None
    meta: dict[str, Any] = field(default_factory=dict)


def _mime(filename: str, declared: str | None) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        return "application/pdf"
    if name.endswith(".csv"):
        return "text/csv"
    if name.endswith((".md", ".markdown")):
        return "text/markdown"
    if name.endswith(".txt"):
        return "text/plain"
    return (declared or "application/octet-stream").split(";")[0].strip().lower()


def parse_pdf(data: bytes) -> tuple[str, int]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"## Page {i}\n{text}")
    return "\n\n".join(pages), len(reader.pages)


def statement_summary(data: bytes) -> ParsedDocument:
    """A bank statement CSV becomes a compact monthly summary (raw rows belong in the
    transactions table, imported via /imports/csv)."""
    result = parse_csv(data.decode("utf-8-sig", errors="replace"))
    if not result.rows:
        raise UnsupportedDocumentError("no transactions recognised in this CSV")
    months: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"in": Decimal(0), "out": Decimal(0), "n": 0, "merchants": defaultdict(Decimal)}
    )
    for row in result.rows:
        m = months[row.posted_at.strftime("%Y-%m")]
        m["n"] += 1
        if row.amount < 0:
            m["out"] += -row.amount
            m["merchants"][row.merchant_norm or row.description[:30]] += -row.amount
        else:
            m["in"] += row.amount
    lines = [f"# Bank statement summary ({result.mapper} format)"]
    for month in sorted(months):
        m = months[month]
        top = sorted(m["merchants"].items(), key=lambda kv: -kv[1])[:5]
        lines.append(
            f"## {month}\n{m['n']} transactions. Money in {format_inr(m['in'])}, money out "
            f"{format_inr(m['out'])}. Largest payees: "
            + ", ".join(f"{name} {format_inr(v)}" for name, v in top)
            + "."
        )
    dates = [r.posted_at for r in result.rows]
    return ParsedDocument(
        "\n\n".join(lines),
        "statement",
        "text/csv",
        min(dates),
        max(dates),
        {"mapper": result.mapper, "rows": len(result.rows)},
    )


def parse_upload(filename: str, declared_mime: str | None, data: bytes) -> ParsedDocument:
    mime = _mime(filename, declared_mime)
    if mime in TEXT_TYPES:
        return ParsedDocument(data.decode("utf-8", errors="replace"), "note", mime)
    if mime in PDF_TYPES:
        text, pages = parse_pdf(data)
        if not text.strip():
            raise UnsupportedDocumentError("no extractable text in this PDF (scanned image?)")
        return ParsedDocument(
            text,
            "statement" if "statement" in filename.lower() else "pdf",
            mime,
            meta={"pages": pages},
        )
    if mime in CSV_TYPES:
        return statement_summary(data)
    raise UnsupportedDocumentError(f"unsupported file type {mime!r}; use PDF, CSV, TXT or MD")
