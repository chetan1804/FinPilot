"""Emergency fund check endpoint (ADR-0026)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.emergency import EmergencyOut
from app.services.emergency import EmergencyService

router = APIRouter(
    prefix="/emergency-fund",
    tags=["emergency-fund"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}},
)


@router.get("", response_model=EmergencyOut, summary="Months of spending reachable money covers")
async def check(
    session: SessionDep,
    user_id: UserIdDep,
    months: Annotated[int | None, Query(ge=1, le=24, description="Target in months.")] = None,
) -> EmergencyOut:
    return await EmergencyService(session, user_id).check(months)
