"""Retirement planner endpoints (ADR-0023)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.retirement import RetirementPlanIn, RetirementStatusOut
from app.services.retirement import RetirementService

router = APIRouter(
    prefix="/retirement",
    tags=["retirement"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}},
)


@router.get("", response_model=RetirementStatusOut, summary="Retirement corpus and progress")
async def status(
    session: SessionDep,
    user_id: UserIdDep,
    retire_age: Annotated[int | None, Query(ge=30, le=80)] = None,
) -> RetirementStatusOut:
    """The saved plan; ``retire_age`` tries a different age without saving it."""
    return await RetirementService(session, user_id).status(retire_age=retire_age)


@router.put("", response_model=RetirementStatusOut, summary="Save the retirement plan")
async def save(
    body: RetirementPlanIn, session: SessionDep, user_id: UserIdDep
) -> RetirementStatusOut:
    return await RetirementService(session, user_id).save(body)
