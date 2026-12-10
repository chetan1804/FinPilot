from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ActionProposal, ProposalStatus, Thread


class ThreadRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def create(self, user_id: uuid.UUID, title: str = "New chat") -> Thread:
        thread = Thread(id=uuid.uuid4().hex, user_id=user_id, title=title)
        self.s.add(thread)
        await self.s.flush()
        return thread

    async def get(self, user_id: uuid.UUID, thread_id: str) -> Thread | None:
        return await self.s.scalar(
            select(Thread).where(Thread.id == thread_id, Thread.user_id == user_id)
        )

    async def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> list[Thread]:
        rows = await self.s.scalars(
            select(Thread)
            .where(Thread.user_id == user_id)
            .order_by(Thread.last_active_at.desc())
            .limit(limit)
        )
        return list(rows)

    async def touch(self, thread: Thread, title: str | None = None) -> None:
        thread.last_active_at = datetime.now(UTC)
        if title:
            thread.title = title

    async def delete(self, thread: Thread) -> None:
        await self.s.delete(thread)

    async def pending_proposals(self, user_id: uuid.UUID, thread_id: str) -> list[ActionProposal]:
        rows = await self.s.scalars(
            select(ActionProposal).where(
                ActionProposal.user_id == user_id,
                ActionProposal.thread_id == thread_id,
                ActionProposal.status == ProposalStatus.PENDING,
            )
        )
        return list(rows)

    async def supersede_pending(self, user_id: uuid.UUID, thread_id: str) -> int:
        result = await self.s.execute(
            update(ActionProposal)
            .where(
                ActionProposal.user_id == user_id,
                ActionProposal.thread_id == thread_id,
                ActionProposal.status == ProposalStatus.PENDING,
            )
            .values(
                status=ProposalStatus.REJECTED,
                decided_at=datetime.now(UTC),
                result={"reason": "superseded by a new message"},
            )
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]
