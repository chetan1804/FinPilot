"""Chat threads, SSE streaming, HITL resume, and admin time-travel (ARCHITECTURE §5, §12)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.deps import AgentDeps, AgentLimits
from app.agents.runner import AgentEvent, ChatRunner
from app.api.deps import DbDep, SessionDep, UserIdDep, ai_budget, rate_limit, require_admin
from app.api.errors import ErrorResponse
from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.llm.budget import RequestBudget
from app.repositories.threads import ThreadRepository

router = APIRouter(tags=["chat"], responses={401: {"model": ErrorResponse}})
LOCK_TTL_S = 180
log = get_logger(__name__)


class ThreadOut(BaseModel):
    id: str
    title: str
    last_active_at: datetime


class ThreadCreate(BaseModel):
    title: str = Field(default="New chat", max_length=200)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ResumeIn(BaseModel):
    proposal_id: str | None = None
    decision: Literal["approve", "reject"]


class ThreadDetail(ThreadOut):
    messages: list[dict[str, str]]
    pending_action: dict[str, Any] | None
    summary: str | None = None


class CheckpointOut(BaseModel):
    checkpoint_id: str
    created_at: str | None
    step: int | None
    next: list[str]
    question: str | None
    answer: str | None


class ReplayIn(BaseModel):
    checkpoint_id: str


def _runner(request: Request) -> ChatRunner:
    runner: ChatRunner = request.app.state.chat_runner
    return runner


def build_agent_deps(request: Request, user_id: uuid.UUID, thread_id: str) -> AgentDeps:
    state = request.app.state
    settings = state.settings
    return AgentDeps(
        user_id=user_id,
        thread_id=thread_id,
        db=state.db,
        gateway=state.gateway,
        registry=state.tool_registry,
        services={"text_to_sql": state.text_to_sql, "retriever": state.retriever},
        guard=state.guard,
        memory=state.memory,
        limits=AgentLimits(),
        budget=RequestBudget(
            max_tokens=settings.agent_max_tokens, max_cost_usd=settings.agent_max_cost_usd
        ),
        request_id=request.headers.get("x-request-id"),
        currency=settings.base_currency,
    )


async def _owned_thread(db: Any, user_id: uuid.UUID, thread_id: str) -> None:
    async with db.session(user_id) as s:
        if await ThreadRepository(s).get(user_id, thread_id) is None:
            raise NotFoundError("thread not found")


def _sse(
    request: Request,
    thread_id: str,
    events: AsyncIterator[AgentEvent],
    user_id: uuid.UUID | None = None,
) -> StreamingResponse:
    redis = request.app.state.redis
    key = f"fp:lock:thread:{thread_id}"

    async def body() -> AsyncIterator[str]:
        completed = False
        try:
            async for event in events:
                completed = completed or (event.event == "done" and not event.data.get("cached"))
                yield event.sse()
        finally:
            await redis.delete(key)
        if completed and user_id is not None:
            await _schedule_memory_extraction(request, user_id, thread_id)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _schedule_memory_extraction(request: Request, user_id: uuid.UUID, thread_id: str) -> None:
    """One deferred job per thread: it runs once the thread has been idle for a while, and
    later turns while it is pending are covered by it (it reads the latest state)."""
    state = request.app.state
    if state.memory is None or getattr(state, "arq", None) is None:
        return
    try:
        await state.arq.enqueue_job(
            "extract_memories",
            str(user_id),
            thread_id,
            _job_id=f"mem:{thread_id}",
            _defer_by=state.settings.memory_idle_seconds,
        )
    except Exception as exc:
        log.warning("memory.schedule_failed", error=str(exc)[:200])


async def _lock(request: Request, thread_id: str) -> None:
    acquired = await request.app.state.redis.set(
        f"fp:lock:thread:{thread_id}", "1", nx=True, ex=LOCK_TTL_S
    )
    if not acquired:
        raise ConflictError("this thread is already answering a message")


# ------------------------------------------------------------------ threads


@router.post("/threads", response_model=ThreadOut, status_code=201, summary="Start a chat thread")
async def create_thread(body: ThreadCreate, session: SessionDep, user_id: UserIdDep) -> ThreadOut:
    thread = await ThreadRepository(session).create(user_id, body.title)
    await session.refresh(thread)
    return ThreadOut(id=thread.id, title=thread.title, last_active_at=thread.last_active_at)


@router.get("/threads", response_model=list[ThreadOut], summary="List my chat threads")
async def list_threads(session: SessionDep, user_id: UserIdDep) -> list[ThreadOut]:
    return [
        ThreadOut(id=t.id, title=t.title, last_active_at=t.last_active_at)
        for t in await ThreadRepository(session).list_for_user(user_id)
    ]


@router.get(
    "/threads/{thread_id}", response_model=ThreadDetail, responses={404: {"model": ErrorResponse}}
)
async def get_thread(
    thread_id: str, request: Request, session: SessionDep, user_id: UserIdDep
) -> ThreadDetail:
    thread = await ThreadRepository(session).get(user_id, thread_id)
    if thread is None:
        raise NotFoundError("thread not found")
    runner = _runner(request)
    state = await runner.state(thread_id)
    return ThreadDetail(
        id=thread.id,
        title=thread.title,
        last_active_at=thread.last_active_at,
        messages=[dict(m) for m in state.get("messages", [])],
        pending_action=await runner.pending_interrupt(thread_id),
        summary=state.get("summary"),
    )


@router.delete("/threads/{thread_id}", status_code=204, responses={404: {"model": ErrorResponse}})
async def delete_thread(
    thread_id: str, request: Request, session: SessionDep, user_id: UserIdDep
) -> Response:
    repo = ThreadRepository(session)
    thread = await repo.get(user_id, thread_id)
    if thread is None:
        raise NotFoundError("thread not found")
    await repo.delete(thread)
    await request.app.state.checkpointer.adelete_thread(thread_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ chat


@router.post(
    "/chat/{thread_id}/stream",
    summary="Send a message; streams agent events as Server-Sent Events",
    response_class=StreamingResponse,
    dependencies=[rate_limit("chat"), ai_budget()],  # type: ignore[list-item]
    responses={
        200: {"content": {"text/event-stream": {}}},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def chat_stream(
    thread_id: str, body: ChatIn, request: Request, db: DbDep, user_id: UserIdDep
) -> StreamingResponse:
    await _owned_thread(db, user_id, thread_id)
    await _lock(request, thread_id)
    deps = build_agent_deps(request, user_id, thread_id)
    return _sse(request, thread_id, _runner(request).turn(deps, body.message), user_id)


@router.post(
    "/threads/{thread_id}/resume",
    summary="Approve or reject the pending action; streams the outcome",
    response_class=StreamingResponse,
    dependencies=[rate_limit("chat")],  # type: ignore[list-item]
    responses={200: {"content": {"text/event-stream": {}}}, 404: {"model": ErrorResponse}},
)
async def resume(
    thread_id: str, body: ResumeIn, request: Request, db: DbDep, user_id: UserIdDep
) -> StreamingResponse:
    await _owned_thread(db, user_id, thread_id)
    await _lock(request, thread_id)
    deps = build_agent_deps(request, user_id, thread_id)
    return _sse(request, thread_id, _runner(request).resume(deps, body.model_dump()))


# ------------------------------------------------------------------ admin time-travel


@router.get(
    "/admin/threads/{thread_id}/history",
    response_model=list[CheckpointOut],
    summary="Checkpoints of a thread, newest first (admin)",
    dependencies=[Depends(require_admin)],
    tags=["admin"],
)
async def thread_history(thread_id: str, request: Request, limit: int = 50) -> list[CheckpointOut]:
    graph = _runner(request).graph
    out: list[CheckpointOut] = []
    config = {"configurable": {"thread_id": thread_id}}
    async for snap in graph.aget_state_history(config, limit=min(limit, 200)):  # type: ignore[arg-type]
        values = snap.values or {}
        out.append(
            CheckpointOut(
                checkpoint_id=str(snap.config["configurable"]["checkpoint_id"]),
                created_at=snap.created_at,
                step=(snap.metadata or {}).get("step"),
                next=list(snap.next),
                question=values.get("question"),
                answer=values.get("answer"),
            )
        )
    if not out:
        raise NotFoundError("no checkpoints for this thread")
    return out


@router.post(
    "/admin/threads/{thread_id}/replay",
    summary="Fork and re-run one of your own threads from a checkpoint (admin, streams SSE)",
    response_class=StreamingResponse,
    tags=["admin"],
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def replay(
    thread_id: str,
    body: ReplayIn,
    request: Request,
    db: DbDep,
    user_id: UserIdDep,
    _admin: Any = Depends(require_admin),
) -> StreamingResponse:
    # Replays run as the thread owner; to avoid impersonation, only the admin's own threads.
    await _owned_thread(db, user_id, thread_id)
    await _lock(request, thread_id)
    deps = build_agent_deps(request, user_id, thread_id)
    return _sse(request, thread_id, _runner(request).replay(deps, body.checkpoint_id))
