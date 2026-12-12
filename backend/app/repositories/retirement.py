"""Retirement plan persistence (ADR-0023)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RetirementPlan


class RetirementRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, user_id: uuid.UUID) -> RetirementPlan | None:
        stmt = select(RetirementPlan).where(RetirementPlan.user_id == user_id)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add(self, plan: RetirementPlan) -> RetirementPlan:
        self.s.add(plan)
        await self.s.flush()
        return plan
