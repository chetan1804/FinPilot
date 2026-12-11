"""Eval harness + regression gate.

    cd backend && PYTHONPATH=..:. FINPILOT_TODAY=2026-12-10 uv run python -m evals.ci \
        [--suites routing,guardrails,receipts,rag] [--mode replay|record|auto|off] \
        [--update-baselines] [--check-results qa,categorization]

Each suite runs inside ``llm_replay.replay(evals/cassettes/<suite>.yaml)``. In CI the mode is
``replay``: no models, no network, same bytes every run; a prompt or request change that is not
re-recorded fails loudly with a diff (``make eval-record`` refreshes cassettes against local
models).

Replayed suites are those whose model requests depend only on the dataset (routing, guardrails,
receipts, RAG retrieval). The Q&A and categorization suites put database ids into prompts, so they
cannot replay against a freshly seeded CI database; ``make eval`` runs them live and
``--check-results`` gates their committed latest results against the same thresholds.

The gate (``evals/thresholds.yaml``): every listed metric must meet its floor (or ceiling, for
``{max: x}``), and must not regress by more than ``max_drop`` against
``evals/baselines/<suite>.json``.
Latency metrics are never gated (meaningless under replay).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import yaml

from evals.common import BASELINES, EVALS_DIR, RESULTS, write_result

CASSETTES = EVALS_DIR / "cassettes"
THRESHOLDS = EVALS_DIR / "thresholds.yaml"
# model downloads (fastembed reranker, tokenizers) are not LLM traffic: never record them
PASSTHROUGH = ["huggingface.co", "cdn-lfs.huggingface.co", "cas-bridge.xethub.hf.co",
               "storage.googleapis.com", "github.com", "objects.githubusercontent.com"]  # fmt: skip


async def _routing() -> dict[str, Any]:
    from evals.routing.run import run

    return await run(None, None)


async def _guardrails() -> dict[str, Any]:
    from evals.guardrails.run import run

    return await run("guardrails.holdout.v2.jsonl", "local", "always", "critic")


async def _receipts() -> dict[str, Any]:
    from evals.receipts.run import run

    return await run(None)


async def _rag() -> dict[str, Any]:
    from app.core.settings import get_settings
    from app.scripts.ingest_kb import ingest_kb
    from evals.rag.run import run

    # fixed-order re-embed: identical embedding requests on a fresh CI database and locally
    await ingest_kb(get_settings(), reembed=True)
    return await run(False, "fastembed")


SUITES: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
    "routing": _routing,
    "guardrails": _guardrails,
    "receipts": _receipts,
    "rag": _rag,
}


def _get(payload: dict[str, Any], dotted: str) -> Any:
    cur: Any = payload
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def gate(suite: str, payload: dict[str, Any], rules: dict[str, Any], max_drop: float,
         baseline: dict[str, Any] | None) -> list[dict[str, Any]]:  # fmt: skip
    rows = []
    for metric, rule in rules.items():
        value = _get(payload, metric)
        upper = isinstance(rule, dict) and "max" in rule
        limit = float(rule["max"] if upper else (rule["min"] if isinstance(rule, dict) else rule))
        base = _get(baseline, metric) if baseline else None
        problems = []
        if not isinstance(value, (int, float)):
            problems.append("missing")
        else:
            if (value > limit) if upper else (value < limit):
                problems.append(f"{'above' if upper else 'below'} {limit}")
            if isinstance(base, (int, float)):
                drift = (value - base) if upper else (base - value)
                if drift > max_drop + 1e-9:
                    problems.append(f"regressed {drift:+.3f} vs baseline {base}")
        rows.append({"suite": suite, "metric": metric, "value": value, "limit": limit,
                     "direction": "max" if upper else "min", "baseline": base,
                     "ok": not problems, "problems": problems})  # fmt: skip
    return rows


def _summary(rows: list[dict[str, Any]], errors: dict[str, str]) -> str:
    lines = ["| suite | metric | value | gate | baseline | status |", "|---|---|---|---|---|---|"]
    for r in rows:
        sign = "≤" if r["direction"] == "max" else "≥"
        status = "✅" if r["ok"] else "❌ " + "; ".join(r["problems"])
        base = r["baseline"] if r["baseline"] is not None else "—"
        lines.append(f"| {r['suite']} | `{r['metric']}` | {r['value']} | {sign} {r['limit']} | "
                     f"{base} | {status} |")  # fmt: skip
    for suite, err in errors.items():
        lines.append(f"| {suite} | — | — | — | — | ❌ error: {err[:200]} |")
    return "\n".join(lines)


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(text)


async def main_async(args: argparse.Namespace) -> int:
    from llm_replay import replay

    config = yaml.safe_load(THRESHOLDS.read_text()) or {}
    max_drop = float(config.get("max_drop", 0.03))
    rows: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    CASSETTES.mkdir(exist_ok=True)

    for suite in [s for s in args.suites.split(",") if s]:
        if suite not in SUITES:
            errors[suite] = f"unknown suite (known: {', '.join(SUITES)})"
            continue
        print(f"== {suite} (mode={args.mode})", flush=True)
        try:
            cassette = CASSETTES / f"{suite}.yaml"
            with replay(cassette, mode=args.mode, passthrough_hosts=PASSTHROUGH):
                payload = await SUITES[suite]()
        except Exception as exc:
            errors[suite] = f"{type(exc).__name__}: {exc}"
            continue
        baseline_path = BASELINES / f"{suite}.json"
        baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else None
        rows += gate(suite, payload, config.get(suite, {}), max_drop, baseline)
        if args.update_baselines:
            # from this run's payload: not every suite runner rewrites its *-latest.json
            baseline_path.write_text(
                json.dumps({"suite": suite, **payload}, indent=2, default=str), encoding="utf-8"
            )

    for suite in [s for s in args.check_results.split(",") if s]:
        latest = RESULTS / f"{suite}-latest.json"
        if not latest.exists():
            errors[suite] = f"no committed results ({latest.name}); run `make eval`"
            continue
        payload = json.loads(latest.read_text())
        baseline_path = BASELINES / f"{suite}.json"
        baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else None
        rows += gate(suite, payload, config.get(suite, {}), max_drop, baseline)

    report = _summary(rows, errors)
    print(report)
    if summary_file := os.environ.get("GITHUB_STEP_SUMMARY"):
        _append(Path(summary_file), "## Eval gate\n\n" + report + "\n")
    write_result("gate", {"mode": args.mode, "rows": rows, "errors": errors})
    failed = bool(errors) or any(not r["ok"] for r in rows)
    print("EVAL GATE:", "FAILED" if failed else "passed")
    return 1 if failed else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suites", default="routing,guardrails,receipts,rag")
    parser.add_argument("--mode", default=os.environ.get("LLM_REPLAY_MODE", "replay"),
                        choices=["replay", "record", "auto", "off"])  # fmt: skip
    parser.add_argument("--update-baselines", action="store_true")
    parser.add_argument("--check-results", default="")
    sys.exit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()
