"""Net worth data (ADR-0020): items, monthly snapshots and linked-account flows. Owner RLS."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import NetWorthItem, NetWorthSnapshot, Transaction


class NetWorthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def items(self, user_id: uuid.UUID) -> list[NetWorthItem]:
        stmt = (
            select(NetWorthItem)
            .where(NetWorthItem.user_id == user_id)
            .order_by(NetWorthItem.side, NetWorthItem.created_at)
        )
        return list(await self.s.scalars(stmt))

    async def get(self, user_id: uuid.UUID, item_id: uuid.UUID) -> NetWorthItem | None:
        stmt = select(NetWorthItem).where(
            NetWorthItem.user_id == user_id, NetWorthItem.id == item_id
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add(self, item: NetWorthItem) -> NetWorthItem:
        self.s.add(item)
        await self.s.flush()
        return item

    async def delete(self, user_id: uuid.UUID, item_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            delete(NetWorthItem).where(NetWorthItem.user_id == user_id, NetWorthItem.id == item_id)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def flows_after(
        self, user_id: uuid.UUID, account_ids: list[uuid.UUID], after: dict[uuid.UUID, date],
        until: date,
    ) -> dict[uuid.UUID, Decimal]:  # fmt: skip
        """Net transaction amount per account, posted after that account's as_of up to until."""
        out: dict[uuid.UUID, Decimal] = {}
        if not account_ids:
            return out
        stmt = (
            select(Transaction.account_id, Transaction.posted_at, func.sum(Transaction.amount))
            .where(
                Transaction.user_id == user_id,
                Transaction.account_id.in_(account_ids),
                Transaction.posted_at <= until,
            )
            .group_by(Transaction.account_id, Transaction.posted_at)
        )
        for account_id, posted_at, total in await self.s.execute(stmt):
            if posted_at > after[account_id]:
                out[account_id] = out.get(account_id, Decimal(0)) + Decimal(total)
        return out

    async def snapshots(self, user_id: uuid.UUID) -> list[NetWorthSnapshot]:
        stmt = (
            select(NetWorthSnapshot)
            .where(NetWorthSnapshot.user_id == user_id)
            .order_by(NetWorthSnapshot.month)
        )
        return list(await self.s.scalars(stmt))

    async def save_snapshot(
        self, user_id: uuid.UUID, month: str, assets: Decimal, liabilities: Decimal,
        source: str = "live",
    ) -> None:  # fmt: skip
        stmt = insert(NetWorthSnapshot).values(
            user_id=user_id, month=month, assets=assets, liabilities=liabilities, source=source
        )
        await self.s.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id", "month"],
                set_={"assets": assets, "liabilities": liabilities, "source": source},
            )
        )
