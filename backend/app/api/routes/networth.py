"""Net worth endpoints (ADR-0020): status, and the assets and liabilities behind it."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.networth import NetWorthItemIn, NetWorthLine, NetWorthStatus
from app.services.networth import NetWorthService

router = APIRouter(
    prefix="/net-worth",
    tags=["net worth"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.get("", response_model=NetWorthStatus, summary="Net worth, allocation and trend")
async def status(session: SessionDep, user_id: UserIdDep) -> NetWorthStatus:
    return await NetWorthService(session, user_id).status()


@router.post("/items", response_model=NetWorthLine, status_code=201, summary="Add an asset or loan")
async def add_item(body: NetWorthItemIn, session: SessionDep, user_id: UserIdDep) -> NetWorthLine:
    return await NetWorthService(session, user_id).add(body)


@router.put("/items/{item_id}", response_model=NetWorthLine, summary="Update an asset or loan")
async def update_item(
    item_id: uuid.UUID, body: NetWorthItemIn, session: SessionDep, user_id: UserIdDep
) -> NetWorthLine:
    return await NetWorthService(session, user_id).update(item_id, body)


@router.delete("/items/{item_id}", status_code=204, response_class=Response)
async def delete_item(item_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> Response:
    await NetWorthService(session, user_id).delete(item_id)
    return Response(status_code=204)
