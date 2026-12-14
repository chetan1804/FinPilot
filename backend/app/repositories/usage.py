"""Reads over the llm_calls cost ledger that aren't admin reports."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LlmCall


class UsageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def cost_since(self, user_id: uuid.UUID, since: datetime) -> Decimal:
        """What one user's AI calls have cost since `since`. Filters on user_id explicitly:
        an admin's RLS policy can see every user's rows."""
        total = await self.s.scalar(
            select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
                LlmCall.user_id == user_id, LlmCall.created_at >= since
            )
        )
        return Decimal(total or 0)
