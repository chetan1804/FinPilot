"""Mutual fund portfolio endpoints (ADR-0017)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Request, Response, UploadFile

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.errors import ValidationFailedError
from app.core.logging import get_logger
from app.ingest.mf import CSV_TEMPLATE
from app.schemas.portfolio import (
    HoldingDetail,
    MfImportSummary,
    PortfolioHistory,
    PortfolioSummary,
)
from app.services.portfolio import PortfolioService

log = get_logger(__name__)

router = APIRouter(
    prefix="/portfolio",
    tags=["portfolio"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
MAX_UPLOAD = 10 * 1024 * 1024


@router.get("", response_model=PortfolioSummary, summary="Holdings, returns, allocation and SIPs")
async def summary(session: SessionDep, user_id: UserIdDep) -> PortfolioSummary:
    return await PortfolioService(session, user_id).summary()


@router.get("/history", response_model=PortfolioHistory, summary="Value vs invested by month")
async def history(session: SessionDep, user_id: UserIdDep) -> PortfolioHistory:
    return await PortfolioService(session, user_id).history()


@router.get("/holdings/{isin}", response_model=HoldingDetail)
async def holding(isin: str, session: SessionDep, user_id: UserIdDep) -> HoldingDetail:
    return await PortfolioService(session, user_id).holding_detail(isin.upper())


@router.get("/template.csv", summary="CSV template for importing fund transactions")
async def template(user_id: UserIdDep) -> Response:
    return Response(
        CSV_TEMPLATE,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="finpilot-mf-template.csv"'},
    )


@router.post(
    "/import",
    response_model=MfImportSummary,
    status_code=201,
    responses={422: {"model": ErrorResponse}},
    summary="Import a CAMS/KFintech CAS PDF or the CSV template (idempotent)",
)
async def import_statement(
    request: Request,
    session: SessionDep,
    user_id: UserIdDep,
    file: Annotated[UploadFile, File(description="Detailed CAS PDF, or the CSV template")],
    password: Annotated[str | None, Form(description="CAS PDF password")] = None,
) -> MfImportSummary:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ValidationFailedError("file larger than 10 MB")
    if not data:
        raise ValidationFailedError("empty file")
    result = await PortfolioService(session, user_id).import_statement(
        data, file.filename or "statement", password or None
    )
    if result.schemes_added:
        # fetch today's NAVs and AMFI categories for the new schemes
        try:
            await request.app.state.arq.enqueue_job("refresh_navs")
        except Exception as exc:  # the import itself succeeded
            log.warning("portfolio.refresh_enqueue_failed", error=str(exc))
    return result
