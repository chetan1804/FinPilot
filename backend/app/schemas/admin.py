from __future__ import annotations

import datetime as dt

from pydantic import BaseModel


class UsageRow(BaseModel):
    key: str
    calls: int
    errors: int
    cache_hits: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms_p50: float
    latency_ms_p95: float


class DailyUsage(BaseModel):
    day: dt.date
    calls: int
    errors: int
    cache_hits: int
    tokens: int
    cost_usd: float


class UsageReport(BaseModel):
    since: dt.date
    totals: UsageRow
    by_day: list[DailyUsage]
    by_task_model: list[UsageRow]
    by_agent: list[UsageRow]
    recent_errors: list[dict[str, str]]
