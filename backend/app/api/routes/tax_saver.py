"""Tax saver endpoints (ADR-0019): deductions, 80C progress, old vs new regime."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.tax import DeductionItem, TaxEntryIn, TaxExcludeIn, TaxProfileIn, TaxSaverStatus
from app.services.tax_saver import TaxSaverService

router = APIRouter(
    prefix="/tax-saver",
    tags=["tax"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
FyQuery = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$", examples=["2026-27"])]


@router.get("", response_model=TaxSaverStatus, summary="Deductions, 80C progress, regime compare")
async def status(session: SessionDep, user_id: UserIdDep, fy: FyQuery = None) -> TaxSaverStatus:
    return await TaxSaverService(session, user_id).status(fy)


@router.put("/profile", response_model=TaxSaverStatus, summary="Set gross salary for a year")
async def save_profile(
    body: TaxProfileIn, session: SessionDep, user_id: UserIdDep
) -> TaxSaverStatus:
    return await TaxSaverService(session, user_id).save_profile(body)


@router.post("/entries", response_model=DeductionItem, status_code=201)
async def add_entry(body: TaxEntryIn, session: SessionDep, user_id: UserIdDep) -> DeductionItem:
    return await TaxSaverService(session, user_id).add_entry(body)


@router.delete("/entries/{entry_id}", status_code=204)
async def delete_entry(entry_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> Response:
    await TaxSaverService(session, user_id).delete_entry(entry_id)
    return Response(status_code=204)


@router.post("/exclusions", response_model=TaxSaverStatus, summary="Rule out a detected item")
async def exclude(body: TaxExcludeIn, session: SessionDep, user_id: UserIdDep) -> TaxSaverStatus:
    return await TaxSaverService(session, user_id).exclude(body)


@router.delete("/exclusions", response_model=TaxSaverStatus, summary="Bring back a ruled-out item")
async def restore(
    session: SessionDep,
    user_id: UserIdDep,
    key: Annotated[str, Query(min_length=1, max_length=80)],
    fy: FyQuery = None,
) -> TaxSaverStatus:
    return await TaxSaverService(session, user_id).restore(fy, key)
