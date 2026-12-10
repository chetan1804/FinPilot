"""Supervisor routing eval: route accuracy (and multi-step detection) per router model.

    cd backend && PYTHONPATH=..:. uv run python -m evals.routing.run \
        [--model ollama_chat/qwen2.5:7b-instruct] [--prompt-version 2]
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from collections import Counter
from typing import Any

from app.agents.specialists import SPECIALISTS
from app.agents.state import Intent
from app.core.settings import get_settings
from app.llm.config import ModelSpec, load_models_config
from app.llm.gateway import LLMGateway, StructuredOutputError
from app.prompts import get_prompt, render_prompt
from evals.common import load_jsonl, write_result


async def run(model: str | None, prompt_version: int | None) -> dict[str, Any]:
    settings = get_settings()
    config = load_models_config(
        settings.models_config_path, settings.model_profile, settings.ollama_base_url
    )
    if model:
        base = config.chain("router")[0]
        config.tasks["router"] = [
            ModelSpec(model=model, api_base=base.api_base, max_tokens=base.max_tokens)
        ]
    gateway = LLMGateway(config)
    cases = load_jsonl("routing.v1.jsonl")
    rows: list[dict[str, Any]] = []
    confusion: Counter[str] = Counter()
    for c in cases:
        prompt = render_prompt(
            "supervisor/route",
            version=prompt_version,
            question=c["q"],
            history=[],
            knowledge_enabled="knowledge" in SPECIALISTS,
            document_enabled="document" in SPECIALISTS,
        )
        start = time.perf_counter()
        try:
            intent = await gateway.structured(
                "router", [{"role": "user", "content": prompt}], Intent
            )
            route: str = intent.route
            multi = intent.multi_step
        except StructuredOutputError:
            route, multi = "error", False
        ok = route in c["route"]
        rows.append(
            {
                "q": c["q"],
                "expected": c["route"],
                "got": route,
                "ok": ok,
                "multi_expected": bool(c.get("multi")),
                "multi_got": multi,
                "latency_s": round(time.perf_counter() - start, 2),
            }
        )
        if not ok:
            confusion[f"{c['route'][0]}->{route}"] += 1
        print(f"{'ok ' if ok else 'BAD'} {route:<12} {c['q']}", flush=True)
    return {
        "dataset": "routing.v1.jsonl",
        "n": len(rows),
        "model": config.chain("router")[0].model,
        "prompt_version": get_prompt("supervisor/route", prompt_version).version,
        "route_accuracy": round(sum(r["ok"] for r in rows) / len(rows), 4),
        "multi_step_accuracy": round(
            sum(r["multi_expected"] == r["multi_got"] for r in rows) / len(rows), 4
        ),
        "latency_s_p50": round(statistics.median(r["latency_s"] for r in rows), 2),
        "confusions": dict(confusion.most_common()),
        "cases": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--prompt-version", type=int)
    args = parser.parse_args()
    report = asyncio.run(run(args.model, args.prompt_version))
    print(
        f"route_accuracy={report['route_accuracy']} multi={report['multi_step_accuracy']} "
        f"p50={report['latency_s_p50']}s model={report['model']} "
        f"prompt=v{report['prompt_version']} -> {write_result('routing', report)}"
    )


if __name__ == "__main__":
    main()
