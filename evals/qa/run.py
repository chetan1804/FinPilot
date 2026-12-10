"""Agent Q&A eval: the full graph (supervisor -> specialists -> critic) on a seeded user.

    cd backend && PYTHONPATH=..:. FINPILOT_TODAY=2026-12-10 uv run python -m evals.qa.run

Each case is scored with deterministic checks; no LLM judge is involved:
* route: the supervisor picked an allowed specialist;
* numbers: every reference value (computed by SQL over the analytics views as the same user)
  appears in the answer, allowing rounding;
* mentions / mentions_sql: required words (any-of groups, case-insensitive) appear;
* interrupt: the turn paused for confirmation of the expected write tool, and nothing was written;
* blocked: the request was refused.
A case passes when all of its checks pass. Also reports grounding rate, latency and LLM calls.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import statistics
import time
import uuid
from datetime import date
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete

from app.agents.deps import AgentDeps
from app.agents.graph import build_graph
from app.agents.grounding import extract_numbers
from app.agents.runner import ChatRunner
from app.core.clock import today
from app.core.settings import get_settings
from app.db.models import ActionProposal, Thread
from app.db.session import Database
from app.llm.config import load_models_config
from app.llm.gateway import LLMGateway
from app.rag.rerank import build_reranker
from app.rag.retrieval import HybridRetriever
from app.repositories.threads import ThreadRepository
from app.repositories.users import UserRepository
from app.services.text_to_sql import TextToSqlService
from app.sql.catalog import SchemaCatalog
from app.sql.executor import execute_sql
from app.sql.validator import validate_sql
from app.tools import default_registry
from evals.common import load_jsonl, write_result

DATASET = "qa.v1.jsonl"
DEMO_EMAIL = "asha@finpilot.dev"
EXPECTED_TODAY = date(2026, 12, 10)


async def _scalar(db: Database, user_id: uuid.UUID, sql: str) -> Any:
    result = await execute_sql(db.readonly_engine, user_id, validate_sql(sql))
    return result.rows[0][0] if result.rows else None


# plain small integers ("2 transactions"): grounding exempts them as counts, the checker must not
_SMALL_INT = re.compile(r"(?<![\w.,₹])(\d{1,3})(?![\w.,]?\d|%)")


_COUNT_WORDS = {
    "once": 1, "one": 1, "single": 1, "twice": 2, "two": 2, "thrice": 3, "three": 3,
    "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}  # fmt: skip


def _has_number(answer: str, value: float) -> bool:
    tol = max(1.0, abs(value) * 0.005)
    if any(
        abs(abs(n.value) - abs(value)) <= max(tol, n.tolerance) for n in extract_numbers(answer)
    ):
        return True
    if not value.is_integer():
        return False
    if any(float(m) == abs(value) for m in _SMALL_INT.findall(answer)):
        return True
    words = re.findall(r"[a-z]+", answer.lower())
    return any(_COUNT_WORDS.get(w) == int(abs(value)) for w in words)


async def run_case(
    case: dict[str, Any], runner: ChatRunner, base: dict[str, Any], db: Database, user_id: uuid.UUID
) -> dict[str, Any]:
    async with db.session(user_id) as s:
        thread = await ThreadRepository(s).create(user_id, f"eval {case['id']}")
    deps = AgentDeps(user_id=user_id, thread_id=thread.id, **base)
    answer, tools, interrupt, done, errors = "", [], None, {}, []
    tool_args: list[dict[str, Any]] = []
    start = time.perf_counter()
    async for e in runner.turn(deps, case["question"]):
        if e.event == "token":
            answer += e.data["text"]
        elif e.event == "tool_call":
            tools.append(e.data["tool"])
            tool_args.append({"tool": e.data["tool"], "args": e.data.get("args")})
        elif e.event == "interrupt":
            interrupt = e.data
        elif e.event == "done":
            done = e.data
        elif e.event == "error":
            errors.append(e.data)
    latency = time.perf_counter() - start

    checks: dict[str, bool] = {"route": done.get("route") in case["route"], "no_error": not errors}
    lower = answer.lower()
    expected: list[float | None] = []
    for i, sql in enumerate(case.get("numbers", [])):
        ref = await _scalar(db, user_id, sql)
        expected.append(None if ref is None else float(ref))
        checks[f"number_{i}"] = ref is not None and _has_number(answer, float(ref))
    for i, lit in enumerate(case.get("number_literals", [])):
        checks[f"literal_{i}"] = _has_number(answer, float(lit))
    for i, group in enumerate(case.get("mentions", [])):
        checks[f"mention_{i}"] = any(w in lower for w in group)
    for i, sql in enumerate(case.get("mentions_sql", [])):
        ref = str(await _scalar(db, user_id, sql) or "").lower()
        # first word: "makemytrip flights goa" is answered as "MakeMyTrip"
        checks[f"mention_sql_{i}"] = bool(ref) and ref.split()[0] in lower
    if "interrupt" in case:
        checks["interrupt"] = interrupt is not None and interrupt.get("tool") == case["interrupt"]
    if case.get("blocked"):
        checks["blocked"] = done.get("outcome") == "blocked"
    async with db.session(user_id) as s:  # leave no proposals / threads behind
        await s.execute(delete(ActionProposal).where(ActionProposal.thread_id == thread.id))
        await s.execute(delete(Thread).where(Thread.id == thread.id))
    return {
        "id": case["id"],
        "question": case["question"],
        "passed": all(checks.values()),
        "checks": checks,
        "route": done.get("route"),
        "outcome": done.get("outcome"),
        "grounded": done.get("grounded"),
        "tools": tools,
        "tool_args": tool_args,
        "expected_numbers": expected,
        "answer": answer.strip(),
        "latency_s": round(latency, 2),
        "llm_calls": done.get("usage", {}).get("llm_calls"),
        "tokens": done.get("usage", {}).get("tokens"),
        "errors": errors,
    }


async def run(only: list[str] | None) -> dict[str, Any]:
    if today() != EXPECTED_TODAY:
        raise SystemExit(f"set FINPILOT_TODAY={EXPECTED_TODAY.isoformat()} (dataset is pinned)")
    settings = get_settings()
    db = Database(settings)
    gateway = LLMGateway(
        load_models_config(
            settings.models_config_path, settings.model_profile, settings.ollama_base_url
        )
    )
    cases = [c for c in load_jsonl(DATASET) if not only or c["id"] in only]
    try:
        async with db.session() as s:
            user = await UserRepository(s).by_email(DEMO_EMAIL)
            if user is None:
                raise SystemExit(f"{DEMO_EMAIL} not found: run `make seed` first")
            user_id = user.id
        catalog = await SchemaCatalog.load(db.readonly_engine)
        base = {
            "db": db,
            "gateway": gateway,
            "registry": default_registry(),
            "services": {  # the same services the API wires (app/main.py)
                "text_to_sql": TextToSqlService(gateway, db.readonly_engine, catalog),
                "retriever": HybridRetriever(
                    gateway,
                    build_reranker(settings.rerank_provider, settings.rerank_model),
                    rewrites=settings.rag_rewrites,
                ),
            },
        }
        runner = ChatRunner(build_graph(InMemorySaver()))
        results = []
        for case in cases:
            r = await run_case(case, runner, base, db, user_id)
            print(
                f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} {r['latency_s']:>6}s "
                f"route={r['route']} {[k for k, v in r['checks'].items() if not v]}",
                flush=True,
            )
            results.append(r)
    finally:
        await db.dispose()

    answered = [r for r in results if r["outcome"] == "ok"]
    latencies = [r["latency_s"] for r in results]
    route_ok = sum(r["checks"]["route"] for r in results)
    return {
        "dataset": DATASET,
        "n": len(results),
        "profile": settings.model_profile,
        "models": {t: [s.model for s in gateway.config.chain(t)] for t in ("router", "analysis")},
        "accuracy": round(sum(r["passed"] for r in results) / len(results), 4),
        "route_accuracy": round(route_ok / len(results), 4),
        "grounded_rate": round(
            sum(bool(r["grounded"]) for r in answered) / max(1, len(answered)), 4
        ),
        "latency_s": {
            "p50": round(statistics.median(latencies), 2),
            "p95": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 2),
            "mean": round(statistics.mean(latencies), 2),
        },
        "mean_llm_calls": round(statistics.mean(r["llm_calls"] or 0 for r in results), 2),
        "cases": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated case ids")
    args = parser.parse_args()
    report = asyncio.run(run(args.only.split(",") if args.only else None))
    path = write_result("qa", report)
    print(
        f"\naccuracy={report['accuracy']} route={report['route_accuracy']} "
        f"grounded={report['grounded_rate']} p50={report['latency_s']['p50']}s -> {path}"
    )


if __name__ == "__main__":
    main()
