"""Shared eval helpers: dataset loading, result files, baseline comparison."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
DATASETS = EVALS_DIR / "datasets"
RESULTS = EVALS_DIR / "results"
BASELINES = EVALS_DIR / "baselines"


def load_jsonl(name: str) -> list[dict[str, Any]]:
    path = DATASETS / name
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def git_sha() -> str:
    try:
        return (
            subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            or "uncommitted"
        )
    except OSError:
        return "uncommitted"


def write_result(suite: str, payload: dict[str, Any]) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    payload = {"suite": suite, "created_at": stamp, "git": git_sha(), **payload}
    path = RESULTS / f"{suite}-{stamp}.json"
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    (RESULTS / f"{suite}-latest.json").write_text(
        json.dumps(payload, indent=2, default=str), encoding="utf-8"
    )
    return path
