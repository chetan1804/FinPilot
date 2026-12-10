"""Admin usage dashboard over llm_calls: calls, tokens, cost, cache hits, errors, latency."""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, case, cast, func, select

from app.api.deps import SessionDep, rate_limit, require_admin
from app.api.errors import ErrorResponse
from app.core.clock import today
from app.db.models import LlmCall
from app.schemas.admin import DailyUsage, UsageReport, UsageRow

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin), rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)


def _metrics() -> list[Any]:
    return [
        func.count().label("calls"),
        func.sum(case((LlmCall.success.is_(False), 1), else_=0)).label("errors"),
        func.sum(case((LlmCall.cache_hit.is_(True), 1), else_=0)).label("cache_hits"),
        func.coalesce(func.sum(LlmCall.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(LlmCall.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(LlmCall.cost_usd), 0).label("cost_usd"),
        func.coalesce(func.percentile_cont(0.5).within_group(LlmCall.latency_ms), 0).label("p50"),
        func.coalesce(func.percentile_cont(0.95).within_group(LlmCall.latency_ms), 0).label("p95"),
    ]


def _row(key: str, r: Any) -> UsageRow:
    return UsageRow(
        key=key,
        calls=int(r.calls or 0),
        errors=int(r.errors or 0),
        cache_hits=int(r.cache_hits or 0),
        prompt_tokens=int(r.prompt_tokens or 0),
        completion_tokens=int(r.completion_tokens or 0),
        cost_usd=round(float(r.cost_usd or 0), 6),
        latency_ms_p50=round(float(r.p50 or 0), 1),
        latency_ms_p95=round(float(r.p95 or 0), 1),
    )


@router.get("/usage", response_model=UsageReport, summary="LLM usage across all users (admin)")
async def usage(session: SessionDep, days: int = Query(30, ge=1, le=365)) -> UsageReport:
    since = today() - dt.timedelta(days=days - 1)
    start = dt.datetime.combine(since, dt.time.min, tzinfo=dt.UTC)
    window = LlmCall.created_at >= start

    total = (await session.execute(select(*_metrics()).where(window))).one()
    day = cast(func.timezone("UTC", LlmCall.created_at), Date).label("day")
    daily = await session.execute(
        select(
            day,
            func.count().label("calls"),
            func.sum(case((LlmCall.success.is_(False), 1), else_=0)).label("errors"),
            func.sum(case((LlmCall.cache_hit.is_(True), 1), else_=0)).label("cache_hits"),
            func.coalesce(func.sum(LlmCall.prompt_tokens + LlmCall.completion_tokens), 0).label(
                "tokens"
            ),
            func.coalesce(func.sum(LlmCall.cost_usd), 0).label("cost_usd"),
        )
        .where(window)
        .group_by(day)
        .order_by(day)
    )
    by_tm = await session.execute(
        select(LlmCall.task, LlmCall.model, *_metrics())
        .where(window)
        .group_by(LlmCall.task, LlmCall.model)
        .order_by(func.count().desc())
    )
    agent = func.coalesce(LlmCall.agent, "-").label("agent")
    by_agent = await session.execute(
        select(agent, *_metrics()).where(window).group_by(agent).order_by(func.count().desc())
    )
    errors = await session.execute(
        select(LlmCall.created_at, LlmCall.task, LlmCall.model, LlmCall.error)
        .where(window, LlmCall.success.is_(False))
        .order_by(LlmCall.created_at.desc())
        .limit(20)
    )
    return UsageReport(
        since=since,
        totals=_row("total", total),
        by_day=[
            DailyUsage(
                day=r.day,
                calls=r.calls,
                errors=int(r.errors or 0),
                cache_hits=int(r.cache_hits or 0),
                tokens=int(r.tokens or 0),
                cost_usd=round(float(r.cost_usd or 0), 6),
            )
            for r in daily
        ],
        by_task_model=[_row(f"{r.task} · {r.model}", r) for r in by_tm],
        by_agent=[_row(r.agent, r) for r in by_agent],
        recent_errors=[
            {
                "at": r.created_at.isoformat(),
                "task": r.task,
                "model": r.model,
                "error": (r.error or "")[:200],
            }
            for r in errors
        ],
    )
