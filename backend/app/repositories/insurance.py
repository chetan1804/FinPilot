"""Insurance policies and profile (ADR-0025). Owner RLS."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import InsurancePolicy, InsuranceProfile


class InsuranceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def policies(self, user_id: uuid.UUID) -> list[InsurancePolicy]:
        stmt = (
            select(InsurancePolicy)
            .where(InsurancePolicy.user_id == user_id)
            .order_by(InsurancePolicy.kind, InsurancePolicy.created_at)
        )
        return list(await self.s.scalars(stmt))

    async def get(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> InsurancePolicy | None:
        stmt = select(InsurancePolicy).where(
            InsurancePolicy.user_id == user_id, InsurancePolicy.id == policy_id
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add(self, policy: InsurancePolicy) -> InsurancePolicy:
        self.s.add(policy)
        await self.s.flush()
        return policy

    async def delete(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            delete(InsurancePolicy).where(
                InsurancePolicy.user_id == user_id, InsurancePolicy.id == policy_id
            )
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def profile(self, user_id: uuid.UUID) -> InsuranceProfile | None:
        stmt = select(InsuranceProfile).where(InsuranceProfile.user_id == user_id)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add_profile(self, profile: InsuranceProfile) -> InsuranceProfile:
        self.s.add(profile)
        await self.s.flush()
        return profile
