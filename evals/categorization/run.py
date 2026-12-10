"""Categorisation eval: accuracy of rules -> kNN -> LLM against held-out narrations.

Runs against a seeded demo user so kNN can use that user's labelled history:

    cd backend && PYTHONPATH=..:. uv run python -m evals.categorization.run [--modes rules,knn,full]

Reports accuracy overall, per mode (ablation) and per stage, plus the share of items that
reached the LLM (cost proxy) and latency. Writes evals/results/categorization-*.json.
"""

from __future__ import annotations

import argparse
import asyncio
import time
from collections import Counter, defaultdict
from typing import Any

from app.core.settings import get_settings
from app.core.text import normalize_merchant
from app.db.session import Database
from app.llm.config import load_models_config
from app.llm.gateway import LLMGateway
from app.ml.categorizer import CategorizeInput
from app.repositories.users import UserRepository
from app.services.categorization import CategorizationService
from evals.common import load_jsonl, write_result

DATASET = "categorization.v1.jsonl"
DEMO_EMAIL = "asha@finpilot.dev"


async def run(modes: list[str], email: str) -> dict[str, Any]:
    settings = get_settings()
    db = Database(settings)
    gateway = LLMGateway(
        load_models_config(
            settings.models_config_path, settings.model_profile, settings.ollama_base_url
        )
    )
    cases = load_jsonl(DATASET)
    items = [
        CategorizeInput(
            c["id"], c["description"], normalize_merchant(c["description"]), c["amount"]
        )
        for c in cases
    ]
    labels = {c["id"]: c["label"] for c in cases}
    hints = {c["id"]: c["stage_hint"] for c in cases}
    report: dict[str, Any] = {
        "dataset": DATASET,
        "n": len(cases),
        "profile": settings.model_profile,
        "modes": {},
    }
    try:
        async with db.session() as s:
            user = await UserRepository(s).by_email(email)
            if user is None:
                raise SystemExit(f"{email} not found: run `make seed` first")
            user_id = user.id
        async with db.session(user_id) as s:
            svc = CategorizationService(s, user_id, gateway)
            filled = await svc.backfill_embeddings()
            report["embedded_history"] = filled
        for mode in modes:
            async with db.session(user_id) as s:
                svc = CategorizationService(s, user_id, gateway)
                pipeline = await svc.build(use_llm=mode == "full", use_knn=mode in ("knn", "full"))
                start = time.perf_counter()
                decisions = await pipeline.categorize(items)
                elapsed = time.perf_counter() - start
            correct = [d for d in decisions if d.category == labels[d.key]]
            by_stage: dict[str, Counter[str]] = defaultdict(Counter)
            for d in decisions:
                by_stage[d.source.value]["total"] += 1
                by_stage[d.source.value]["correct"] += int(d.category == labels[d.key])
            by_hint: dict[str, Counter[str]] = defaultdict(Counter)
            for d in decisions:
                by_hint[hints[d.key]]["total"] += 1
                by_hint[hints[d.key]]["correct"] += int(d.category == labels[d.key])
            report["modes"][mode] = {
                "accuracy": round(len(correct) / len(cases), 4),
                "coverage": round(sum(1 for d in decisions if d.category) / len(cases), 4),
                "llm_share": round(by_stage["llm"]["total"] / len(cases), 4)
                if "llm" in by_stage
                else 0.0,
                "seconds": round(elapsed, 2),
                "by_stage": {
                    k: {"n": v["total"], "precision": round(v["correct"] / v["total"], 4)}
                    for k, v in by_stage.items()
                },
                "by_case_type": {
                    k: {"n": v["total"], "accuracy": round(v["correct"] / v["total"], 4)}
                    for k, v in by_hint.items()
                },
                "errors": [
                    {
                        "id": d.key,
                        "expected": labels[d.key],
                        "got": d.category,
                        "stage": d.source.value,
                        "reason": d.reason,
                    }
                    for d in decisions
                    if d.category != labels[d.key]
                ],
            }
    finally:
        await db.dispose()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", default="rules,knn,full")
    parser.add_argument("--email", default=DEMO_EMAIL)
    args = parser.parse_args()
    report = asyncio.run(run(args.modes.split(","), args.email))
    path = write_result("categorization", report)
    print(f"\nCategorisation eval ({report['n']} cases, profile={report['profile']})")
    print(f"{'mode':<8}{'accuracy':>10}{'coverage':>10}{'llm share':>11}{'seconds':>9}")
    for mode, m in report["modes"].items():
        print(
            f"{mode:<8}{m['accuracy']:>10.1%}{m['coverage']:>10.1%}{m['llm_share']:>11.1%}{m['seconds']:>9}"
        )
    print(f"\nwritten: {path}")


if __name__ == "__main__":
    main()
