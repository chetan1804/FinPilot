"""Long-term memory: users can see, add and delete what the assistant remembers about them."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response

from app.api.deps import UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.errors import NotFoundError, ValidationFailedError
from app.memory.store import PgMemoryStore
from app.schemas.memory import MemoryCandidate, MemoryCreate, MemoryOut

router = APIRouter(
    prefix="/memories",
    tags=["memories"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}},
)


def _store(request: Request) -> PgMemoryStore:
    store: PgMemoryStore | None = request.app.state.memory
    if store is None:
        raise NotFoundError("long-term memory is disabled")
    return store


def _out(m: object) -> MemoryOut:
    return MemoryOut.model_validate(m, from_attributes=True)


@router.get("", response_model=list[MemoryOut], summary="What the assistant remembers about you")
async def list_memories(request: Request, user_id: UserIdDep) -> list[MemoryOut]:
    return [_out(m) for m in await _store(request).list_for_user(user_id)]


@router.post(
    "",
    response_model=MemoryOut,
    status_code=201,
    summary="Tell the assistant something to remember",
    responses={422: {"model": ErrorResponse}},
)
async def add_memory(body: MemoryCreate, request: Request, user_id: UserIdDep) -> MemoryOut:
    created = await _store(request).add(user_id, [MemoryCandidate(**body.model_dump())])
    if not created:
        raise ValidationFailedError("this is already remembered (or the limit is reached)")
    return _out(created[0])


@router.delete(
    "/{memory_id}",
    status_code=204,
    summary="Forget one memory",
    responses={404: {"model": ErrorResponse}},
)
async def delete_memory(memory_id: uuid.UUID, request: Request, user_id: UserIdDep) -> Response:
    if not await _store(request).delete(user_id, memory_id):
        raise NotFoundError("memory not found")
    return Response(status_code=204)


@router.delete("", status_code=204, summary="Forget everything")
async def delete_all_memories(request: Request, user_id: UserIdDep) -> Response:
    await _store(request).delete(user_id)
    return Response(status_code=204)
