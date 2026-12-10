"""A single source of 'today', overridable for deterministic evals (FINPILOT_TODAY=YYYY-MM-DD)."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime


def today() -> date:
    override = os.environ.get("FINPILOT_TODAY")
    if override:
        return date.fromisoformat(override)
    return datetime.now(UTC).date()
