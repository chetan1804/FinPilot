"""Family shares (ADR-0026). RLS shows a share to its owner and its viewer only."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import FamilyShare, User


class FamilyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def shares(self, user_id: uuid.UUID) -> list[tuple[FamilyShare, User, User]]:
        """Every share the user is part of, with (owner, viewer)."""
        owner, viewer = aliased(User), aliased(User)
        stmt = (
            select(FamilyShare, owner, viewer)
            .join(owner, owner.id == FamilyShare.owner_id)
            .join(viewer, viewer.id == FamilyShare.viewer_id)
            .where((FamilyShare.owner_id == user_id) | (FamilyShare.viewer_id == user_id))
            .order_by(FamilyShare.created_at)
        )
        return [(f, o, v) for f, o, v in await self.s.execute(stmt)]

    async def exists(self, owner_id: uuid.UUID, viewer_id: uuid.UUID) -> bool:
        stmt = select(FamilyShare.id).where(
            FamilyShare.owner_id == owner_id, FamilyShare.viewer_id == viewer_id
        )
        return (await self.s.scalar(stmt)) is not None

    async def add(self, owner_id: uuid.UUID, viewer_id: uuid.UUID) -> FamilyShare:
        share = FamilyShare(owner_id=owner_id, viewer_id=viewer_id)
        self.s.add(share)
        await self.s.flush()
        return share

    async def delete(self, user_id: uuid.UUID, share_id: uuid.UUID) -> FamilyShare | None:
        """Remove a share the user owns or views; returns it, or None if there is none."""
        stmt = (
            delete(FamilyShare)
            .where(
                FamilyShare.id == share_id,
                (FamilyShare.owner_id == user_id) | (FamilyShare.viewer_id == user_id),
            )
            .returning(FamilyShare)
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()
