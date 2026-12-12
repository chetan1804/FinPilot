"""Upcoming payments endpoint (ADR-0024)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.upcoming import UpcomingOut
from app.services.upcoming import UpcomingService

router = APIRouter(
    prefix="/upcoming",
    tags=["upcoming payments"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}},
)


@router.get("", response_model=UpcomingOut, summary="Payments due in the next days")
async def upcoming(
    session: SessionDep, user_id: UserIdDep, days: Annotated[int, Query(ge=7, le=120)] = 30
) -> UpcomingOut:
    return await UpcomingService(session, user_id).upcoming(days)
