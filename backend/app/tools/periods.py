"""Date ranges for tools. The model passes one short string; code turns it into dates (models are
bad at calendar arithmetic, and "today" must come from the clock, not the model's training data).

Accepted forms:
* presets: this_month, last_month, last_3_months, last_6_months, last_12_months, this_year,
  last_year  ("last_N_months" = the N full months before the current one)
* a month ``2026-10``, a year ``2026``, or a range ``2026-01-15..2026-03-31``

A flat string is much easier for small local models than a nested object: qwen2.5-7B wrapped
nested date fields as {"type": "string", "value": ...} and picked presets for named months.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, Field

from app.core.clock import today as clock_today
from app.services.analytics import add_months, month_bounds

PRESETS = (
    "this_month",
    "last_month",
    "last_3_months",
    "last_6_months",
    "last_12_months",
    "this_year",
    "last_year",
)
PERIOD_HELP = (
    "One of: " + ", ".join(PRESETS) + "; or a month like 2026-10; or a year like 2026; or a "
    "date range like 2026-01-15..2026-03-31. Use the month/year form for named months."
)
_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*(?:\.\.|to|/|,)\s*(\d{4}-\d{2}-\d{2})$")
_MONTH = re.compile(r"^(\d{4})-(\d{1,2})$")
_YEAR = re.compile(r"^(\d{4})$")


def resolve_period(spec: str, today: date) -> tuple[date, date]:
    s = spec.strip().lower().replace(" ", "_")
    month_start, _ = month_bounds(today)
    if s == "this_month":
        return month_start, today
    if s == "last_month":
        return month_bounds(add_months(month_start, -1))
    if s in ("last_3_months", "last_6_months", "last_12_months"):
        n = int(s.split("_")[1])
        return add_months(month_start, -n), month_start - timedelta(days=1)
    if s == "this_year":
        return date(today.year, 1, 1), today
    if s == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if m := _RANGE.match(spec.strip()):
        start, end = date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
        if start > end:
            raise ValueError("period start must be on or before its end")
        return start, end
    if m := _MONTH.match(s):
        first = date(int(m.group(1)), int(m.group(2)), 1)
        start, end = month_bounds(first)
        return start, min(end, today) if start <= today else end
    if m := _YEAR.match(s):
        year = int(m.group(1))
        return date(year, 1, 1), min(date(year, 12, 31), today) if year == today.year else date(
            year, 12, 31
        )
    raise ValueError(f"unrecognised period {spec!r}. {PERIOD_HELP}")


def _coerce(value: Any) -> Any:
    """Accept the legacy object form {"preset": ..., "start": ..., "end": ...} too."""
    if isinstance(value, dict):
        preset, start, end = value.get("preset"), value.get("start"), value.get("end")
        if start and end and preset in (None, "custom"):
            return f"{start}..{end}"
        if preset:
            return preset
    return value


def _check(value: str) -> str:
    resolve_period(value, clock_today())
    return value


PeriodSpec = Annotated[
    str, BeforeValidator(_coerce), AfterValidator(_check), Field(description=PERIOD_HELP)
]


def parse_month(value: str | None, today: date) -> date:
    """'YYYY-MM' -> first day of that month; None/'' -> the current month."""
    if not value:
        return month_bounds(today)[0]
    try:
        year, month = (int(p) for p in value.split("-")[:2])
        return date(year, month, 1)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"month must look like YYYY-MM, got {value!r}") from exc
