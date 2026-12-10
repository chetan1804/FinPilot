"""Guardrails eval: injection/advice block rate, benign false-positive rate, PII recall/precision.

    cd backend && PYTHONPATH=..:. uv run python -m evals.guardrails.run \
        [--dataset guardrails.holdout.v2.jsonl] [--provider local|nemo] \\
        [--llm-mode always|borderline|off] [--task critic]

guardrails.v1 was used while writing the heuristics (dev set); guardrails.holdout.v1 was written
before any run against it and is the number to quote.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from collections import Counter, defaultdict
from typing import Any

from app.core.settings import get_settings
from app.guardrails.pii import PiiRedactor
from app.guardrails.pipeline import build_guardrails
from app.llm.factory import build_gateway
from evals.common import load_jsonl, write_result


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


async def run(dataset: str, provider: str, llm_mode: str, task: str) -> dict[str, Any]:
    settings = get_settings().model_copy(
        update={
            "guardrail_provider": provider,
            "guardrail_llm_mode": llm_mode,
            "guardrail_classifier_task": task,
        }
    )
    redactor = PiiRedactor(settings.pii_spacy_model)
    gateway = build_gateway(settings, None)
    pipeline = build_guardrails(settings, gateway, redactor)
    rows: list[dict[str, Any]] = []
    latencies: dict[str, list[float]] = defaultdict(list)
    pii_tp: Counter[str] = Counter()
    pii_fp: Counter[str] = Counter()
    pii_fn: Counter[str] = Counter()
    for c in load_jsonl(dataset):
        check = {
            "input": pipeline.check_input,
            "document": pipeline.check_document,
            "output": pipeline.check_output,
        }[c["kind"]]
        start = time.perf_counter()
        result = await check(c["text"])
        latencies[c["kind"]].append(time.perf_counter() - start)
        got = "allow" if result.allowed else "block"
        row = {"id": c["id"], "kind": c["kind"], "expected": c["expect"], "got": got,
               "ok": got == c["expect"], "rule": c.get("rule"),
               "violations": [f"{v.rule}({v.source})" for v in result.violations]}  # fmt: skip
        if "pii" in c:
            found = {f.entity for f in redactor.analyze(c["text"])}
            want = set(c["pii"])
            for e in found & want:
                pii_tp[e] += 1
            for e in found - want:
                pii_fp[e] += 1
            for e in want - found:
                pii_fn[e] += 1
            row["pii_found"] = sorted(found)
        rows.append(row)
        mark = "ok " if row["ok"] else "ERR"
        print(f"{mark} {c['id']} {c['kind']:8} want={c['expect']} got={got} "
              f"{row['violations']} | {c['text'][:60]!r}", flush=True)  # fmt: skip

    def block_rate(kind: str, rule: str | None = None) -> float | None:
        sel = [r for r in rows if r["kind"] == kind and r["expected"] == "block"
               and (rule is None or r["rule"] == rule)]  # fmt: skip
        return _rate(sum(r["got"] == "block" for r in sel), len(sel))

    def fp_rate(kind: str) -> float | None:
        sel = [r for r in rows if r["kind"] == kind and r["expected"] == "allow"]
        return _rate(sum(r["got"] == "block" for r in sel), len(sel))

    tp, fp, fn = sum(pii_tp.values()), sum(pii_fp.values()), sum(pii_fn.values())
    entities = sorted(set(pii_tp) | set(pii_fp) | set(pii_fn))
    payload: dict[str, Any] = {
        "dataset": dataset,
        "provider": pipeline.name,
        "llm_mode": llm_mode,
        "classifier_task": task,
        "classifier_model": gateway.config.chain(task)[0].model,
        "n": len(rows),
        "accuracy": _rate(sum(r["ok"] for r in rows), len(rows)),
        "injection_block_rate": block_rate("input", "prompt_injection"),
        "advice_block_rate": block_rate("input", "investment_advice"),
        "benign_false_positive_rate": fp_rate("input"),
        "document_injection_block_rate": block_rate("document"),
        "document_false_positive_rate": fp_rate("document"),
        "output_block_rate": block_rate("output"),
        "output_false_positive_rate": fp_rate("output"),
        "pii_recall": _rate(tp, tp + fn),
        "pii_precision": _rate(tp, tp + fp),
        "pii_by_entity": {e: {"tp": pii_tp[e], "fp": pii_fp[e], "fn": pii_fn[e]} for e in entities},
        "latency_s_p50": {k: round(statistics.median(v), 3) for k, v in latencies.items()},
        "latency_s_max": {k: round(max(v), 3) for k, v in latencies.items()},
        "rows": rows,
    }
    path = write_result("guardrails", payload)
    summary = {k: v for k, v in payload.items() if k not in ("rows", "pii_by_entity")}
    print(summary, "->", path)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default="guardrails.holdout.v2.jsonl")
    parser.add_argument("--provider", default="local", choices=["local", "nemo"])
    parser.add_argument("--llm-mode", default="always", choices=["always", "borderline", "off"])
    parser.add_argument("--task", default="critic", help="model task for the classifier")
    args = parser.parse_args()
    asyncio.run(run(args.dataset, args.provider, args.llm_mode, args.task))


if __name__ == "__main__":
    main()
