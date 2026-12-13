"""Family view endpoints (ADR-0026): the combined summary and who shares with whom."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import DbDep, SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.family import FamilyOut, ShareIn
from app.services.family import FamilyService

router = APIRouter(
    prefix="/family",
    tags=["family"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.get("", response_model=FamilyOut, summary="Your summary and those shared with you")
async def overview(db: DbDep, session: SessionDep, user_id: UserIdDep) -> FamilyOut:
    return await FamilyService(db, session, user_id).overview()


@router.post(
    "/shares",
    response_model=FamilyOut,
    status_code=201,
    summary="Share your summary with another NetFinMantra user",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def share(body: ShareIn, db: DbDep, session: SessionDep, user_id: UserIdDep) -> FamilyOut:
    return await FamilyService(db, session, user_id).share(str(body.email))


@router.delete(
    "/shares/{share_id}", response_model=FamilyOut, summary="Stop a share (either side can)"
)
async def remove(
    share_id: uuid.UUID, db: DbDep, session: SessionDep, user_id: UserIdDep
) -> FamilyOut:
    return await FamilyService(db, session, user_id).remove(share_id)
