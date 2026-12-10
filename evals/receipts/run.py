"""Receipt extraction eval on SYNTHETIC receipt images (see generate.py).

    cd backend && PYTHONPATH=..:. FINPILOT_TODAY=2026-12-10 uv run python -m evals.receipts.run

Field accuracy for merchant (case/space-insensitive containment), date (exact) and total
(within ₹1), plus "all three correct", category accuracy, and calibration of the field-level
confidence: accuracy of fields the system marked confident (>= 0.7) versus fields it flagged
for review. A useful confidence score has the first clearly higher than the second.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import time
from decimal import Decimal
from typing import Any

from app.core.settings import get_settings
from app.llm.config import load_models_config
from app.llm.gateway import LLMGateway, LLMUnavailableError, StructuredOutputError
from app.services.receipts import REVIEW_THRESHOLD, ReceiptService
from evals.common import DATASETS, write_result

CATEGORIES = [
    "Groceries",
    "Food & Dining",
    "Health",
    "Shopping",
    "Education",
    "Transport",
    "Utilities",
    "Entertainment",
    "Travel",
    "Personal Care",
]


def _merchant_ok(expected: str, got: str | None) -> bool:
    if not got:
        return False
    e, g = _norm(expected), _norm(got)
    return e in g or g in e


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


async def run(limit: int | None) -> dict[str, Any]:
    settings = get_settings()
    gateway = LLMGateway(
        load_models_config(
            settings.models_config_path, settings.model_profile, settings.ollama_base_url
        )
    )
    service = ReceiptService(gateway, ingest=None)  # type: ignore[arg-type]
    folder = DATASETS / "receipts"
    labels = [
        json.loads(line)
        for line in (folder / "labels.jsonl").read_text().splitlines()
        if line.strip()
    ][:limit]
    rows = []
    confident: list[bool] = []
    flagged: list[bool] = []
    for lab in labels:
        image = (folder / lab["file"]).read_bytes()
        start = time.perf_counter()
        try:
            draft = await service.extract(image, "image/png", CATEGORIES)
        except (StructuredOutputError, LLMUnavailableError) as exc:
            rows.append(
                {
                    "id": lab["id"],
                    "error": str(exc)[:200],
                    "all_ok": False,
                    "merchant_ok": False,
                    "date_ok": False,
                    "total_ok": False,
                    "category_ok": False,
                    "latency_s": time.perf_counter() - start,
                }
            )
            print(f"ERR  {lab['id']} {exc!s:.80}", flush=True)
            continue
        ok = {
            "merchant": _merchant_ok(lab["merchant"], draft.merchant),
            "date": draft.posted_at is not None and draft.posted_at.isoformat() == lab["date"],
            "total": draft.amount is not None
            and abs(draft.amount - Decimal(lab["total"])) <= Decimal("1.00"),
        }
        for field_name, correct in ok.items():
            (
                confident if getattr(draft.confidence, field_name) >= REVIEW_THRESHOLD else flagged
            ).append(correct)
        rows.append(
            {
                "id": lab["id"],
                "date_format": lab["date_format"],
                "merchant_ok": ok["merchant"],
                "date_ok": ok["date"],
                "total_ok": ok["total"],
                "all_ok": all(ok.values()),
                "category_ok": draft.category == lab["category"],
                "confidence": draft.confidence.model_dump(),
                "needs_review": draft.needs_review,
                "got": {
                    "merchant": draft.merchant,
                    "date": str(draft.posted_at),
                    "total": str(draft.amount),
                    "category": draft.category,
                },
                "latency_s": round(time.perf_counter() - start, 2),
            }
        )
        print(
            f"{'PASS' if all(ok.values()) else 'FAIL'} {lab['id']} {ok} {rows[-1]['latency_s']}s",
            flush=True,
        )
    n = len(rows)

    def rate(key: str) -> float:
        return round(sum(bool(r[key]) for r in rows) / n, 4)

    return {
        "dataset": "receipts (synthetic)",
        "n": n,
        "profile": settings.model_profile,
        "model": [s.model for s in gateway.config.chain("extraction_vision")],
        "merchant_accuracy": rate("merchant_ok"),
        "date_accuracy": rate("date_ok"),
        "total_accuracy": rate("total_ok"),
        "all_fields_accuracy": rate("all_ok"),
        "category_accuracy": rate("category_ok"),
        "calibration": {
            "confident_fields": len(confident),
            "confident_accuracy": round(sum(confident) / len(confident), 4) if confident else None,
            "flagged_fields": len(flagged),
            "flagged_accuracy": round(sum(flagged) / len(flagged), 4) if flagged else None,
        },
        "latency_s_p50": round(statistics.median(r["latency_s"] for r in rows), 2),
        "cases": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    report = asyncio.run(run(args.limit))
    print(
        f"all_fields={report['all_fields_accuracy']} total={report['total_accuracy']} "
        f"date={report['date_accuracy']} merchant={report['merchant_accuracy']} "
        f"-> {write_result('receipts', report)}"
    )


if __name__ == "__main__":
    main()
