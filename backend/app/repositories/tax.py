"""Tax saver data (ADR-0019): per-year profile, the user's own deduction entries, and the bank
transactions a year's deductions are found in. All tables are under owner RLS."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Category, TaxEntry, TaxProfile, Transaction


class TaxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def profile(self, user_id: uuid.UUID, fy: str) -> TaxProfile | None:
        return await self.s.get(TaxProfile, (user_id, fy))

    async def save_profile(
        self,
        user_id: uuid.UUID,
        fy: str,
        annual_salary: Decimal | None,
        parents_senior: bool,
    ) -> None:
        stmt = insert(TaxProfile).values(
            user_id=user_id, fy=fy, annual_salary=annual_salary, parents_senior=parents_senior
        )
        await self.s.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "fy"],
                set_={"annual_salary": annual_salary, "parents_senior": parents_senior},
            )
        )
        await self.s.flush()

    async def entries(self, user_id: uuid.UUID, fy: str) -> list[TaxEntry]:
        stmt = (
            select(TaxEntry)
            .where(TaxEntry.user_id == user_id, TaxEntry.fy == fy)
            .order_by(TaxEntry.created_at)
        )
        return list(await self.s.scalars(stmt))

    async def add_entry(self, entry: TaxEntry) -> TaxEntry:
        self.s.add(entry)
        await self.s.flush()
        return entry

    async def delete_entry(self, user_id: uuid.UUID, entry_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            delete(TaxEntry).where(TaxEntry.user_id == user_id, TaxEntry.id == entry_id)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def bank_transactions(
        self, user_id: uuid.UUID, start: date, end: date
    ) -> list[tuple[uuid.UUID, date, Decimal, str, str | None]]:
        stmt = (
            select(
                Transaction.id,
                Transaction.posted_at,
                Transaction.amount,
                Transaction.description_raw,
                Category.name,
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == user_id,
                Transaction.posted_at >= start,
                Transaction.posted_at <= end,
            )
            .order_by(Transaction.posted_at)
        )
        return [tuple(r) for r in (await self.s.execute(stmt)).all()]  # type: ignore[misc]
