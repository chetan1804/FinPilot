from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from pydantic import BaseModel

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.clock import today
from app.core.errors import ValidationFailedError
from app.llm.budget import CallContext
from app.schemas.analytics import (
    AnomalyReport,
    BudgetStatus,
    ForecastOut,
    GroupBy,
    MonthExplanation,
    PeriodComparison,
    SpendingSummary,
    SubscriptionReport,
)
from app.services.analytics import AnalyticsService, month_bounds
from app.services.imports import ImportService

router = APIRouter(
    tags=["insights"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
MAX_UPLOAD = 5 * 1024 * 1024


class ImportResult(BaseModel):
    batch_id: uuid.UUID
    mapper: str
    rows_total: int
    rows_imported: int
    rows_duplicate: int
    rows_invalid: int
    errors: list[dict[str, object]]
    categorized: dict[str, int]
    categorization_deferred: bool


@router.post(
    "/imports/csv",
    response_model=ImportResult,
    status_code=201,
    summary="Import a bank statement CSV (idempotent; duplicates are skipped)",
)
async def import_csv(
    request: Request,
    session: SessionDep,
    user_id: UserIdDep,
    account_id: Annotated[uuid.UUID, Form()],
    file: Annotated[UploadFile, File(description="HDFC/ICICI/SBI-like or generic CSV")],
    mapper: Annotated[str | None, Form(description="Force a mapper; default auto-detect")] = None,
) -> ImportResult:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise ValidationFailedError("file larger than 5 MB")
    svc = ImportService(session, user_id, request.app.state.gateway)
    summary = await svc.import_csv(
        content, file.filename or "upload.csv", account_id, mapper, ctx=CallContext(user_id=user_id)
    )
    if summary.categorization_deferred:
        await request.app.state.arq.enqueue_job(
            "categorize_transactions", str(user_id), [str(i) for i in summary.inserted_ids]
        )
    return ImportResult(**{k: v for k, v in summary.__dict__.items() if k != "inserted_ids"})


@router.get("/insights/summary", response_model=SpendingSummary)
async def spending_summary(
    session: SessionDep,
    user_id: UserIdDep,
    start: date | None = None,
    end: date | None = None,
    group_by: GroupBy = "category",
    category: str | None = None,
    merchant: str | None = None,
    direction: Annotated[str, Query(pattern="^(debit|credit)$")] = "debit",
) -> SpendingSummary:
    m_start, m_end = month_bounds(today())
    return await AnalyticsService(session, user_id).spending_summary(
        start or m_start, end or m_end, group_by, direction, category, merchant
    )


@router.get("/insights/compare", response_model=PeriodComparison)
async def compare(
    session: SessionDep,
    user_id: UserIdDep,
    a_start: date,
    a_end: date,
    b_start: date,
    b_end: date,
    group_by: GroupBy = "category",
    category: str | None = None,
) -> PeriodComparison:
    return await AnalyticsService(session, user_id).compare_periods(
        a_start, a_end, b_start, b_end, group_by, category
    )


@router.get("/insights/explain-month", response_model=MonthExplanation)
async def explain_month(session: SessionDep, user_id: UserIdDep, month: date) -> MonthExplanation:
    return await AnalyticsService(session, user_id).explain_month(month)


@router.get("/insights/budgets", response_model=list[BudgetStatus])
async def budgets(session: SessionDep, user_id: UserIdDep) -> list[BudgetStatus]:
    return await AnalyticsService(session, user_id).budget_status(today())


@router.get("/insights/subscriptions", response_model=SubscriptionReport)
async def subscriptions(
    session: SessionDep, user_id: UserIdDep, include_inactive: bool = False
) -> SubscriptionReport:
    from app.services.insights import InsightsService

    return await InsightsService(session, user_id).subscriptions(today(), include_inactive)


@router.get("/insights/anomalies", response_model=AnomalyReport)
async def anomalies(
    session: SessionDep, user_id: UserIdDep, since: date | None = None
) -> AnomalyReport:
    from app.services.insights import InsightsService

    return await InsightsService(session, user_id).anomalies(today(), since)


@router.get("/insights/forecast", response_model=ForecastOut)
async def forecast(
    session: SessionDep, user_id: UserIdDep, category: str | None = None
) -> ForecastOut:
    from app.services.insights import InsightsService

    return await InsightsService(session, user_id).forecast(today(), category)
