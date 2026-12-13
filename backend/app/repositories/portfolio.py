"""Mutual fund schemes, NAVs (shared reference data) and users' fund transactions (RLS)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MfNav, MfScheme, MfSchemeHolding, MfTransaction

CHUNK = 1000  # rows per INSERT, well under asyncpg's 32k bind-parameter limit


class PortfolioRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    # -------------------------------------------------------------- schemes

    async def schemes(self, isins: Iterable[str]) -> dict[str, MfScheme]:
        wanted = list(set(isins))
        if not wanted:
            return {}
        rows = await self.s.scalars(select(MfScheme).where(MfScheme.isin.in_(wanted)))
        return {r.isin: r for r in rows}

    async def all_scheme_isins(self) -> set[str]:
        return set(await self.s.scalars(select(MfScheme.isin)))

    async def add_schemes(self, rows: Sequence[dict[str, Any]]) -> int:
        """Insert schemes that do not exist yet; returns how many were added."""
        added = 0
        for i in range(0, len(rows), CHUNK):
            stmt = (
                insert(MfScheme)
                .values(list(rows[i : i + CHUNK]))
                .on_conflict_do_nothing(index_elements=[MfScheme.isin])
                .returning(MfScheme.isin)
            )
            added += len(list((await self.s.execute(stmt)).scalars()))
        return added

    async def update_scheme(self, isin: str, values: dict[str, Any]) -> None:
        await self.s.execute(
            update(MfScheme).where(MfScheme.isin == isin).values(**values, updated_at=func.now())
        )

    async def schemes_named(self, names: Iterable[str]) -> dict[str, MfScheme]:
        """Schemes by exact name, case ignored (to find a regular plan's direct twin)."""
        wanted = {n.lower() for n in names}
        if not wanted:
            return {}
        rows = await self.s.scalars(select(MfScheme).where(func.lower(MfScheme.name).in_(wanted)))
        return {r.name.lower(): r for r in rows}

    async def set_expense_ratios(self, ratios: dict[str, Decimal]) -> int:
        n = 0
        for isin, ter in ratios.items():
            result = await self.s.execute(
                update(MfScheme).where(MfScheme.isin == isin).values(expense_ratio_pct=ter)
            )
            n += result.rowcount  # type: ignore[attr-defined]
        return n

    # -------------------------------------------------------------- holdings (ADR-0021)

    async def holdings(self, isins: Iterable[str]) -> dict[str, list[MfSchemeHolding]]:
        wanted = list(set(isins))
        out: dict[str, list[MfSchemeHolding]] = {}
        if not wanted:
            return out
        stmt = (
            select(MfSchemeHolding)
            .where(MfSchemeHolding.isin.in_(wanted))
            .order_by(MfSchemeHolding.isin, MfSchemeHolding.weight_pct.desc())
        )
        for row in await self.s.scalars(stmt):
            out.setdefault(row.isin, []).append(row)
        return out

    async def replace_holdings(
        self, isin: str, as_of: date, rows: Sequence[tuple[str, str | None, Decimal]]
    ) -> int:
        """Replace a scheme's disclosed holdings with a new disclosure."""
        await self.s.execute(delete(MfSchemeHolding).where(MfSchemeHolding.isin == isin))
        for holding, sector, weight in rows:
            self.s.add(MfSchemeHolding(isin=isin, holding=holding, sector=sector,
                                       weight_pct=weight, as_of=as_of))  # fmt: skip
        await self.s.flush()
        return len(rows)

    # -------------------------------------------------------------- NAVs

    async def add_navs(self, rows: Sequence[dict[str, Any]], overwrite: bool = False) -> int:
        """Insert NAV points. ``overwrite`` replaces an existing point for the same day (AMFI is
        authoritative over a NAV read from a statement)."""
        n = 0
        for i in range(0, len(rows), CHUNK):
            base = insert(MfNav).values(list(rows[i : i + CHUNK]))
            stmt = (
                base.on_conflict_do_update(
                    index_elements=[MfNav.isin, MfNav.nav_date],
                    set_={"nav": base.excluded.nav, "source": base.excluded.source},
                )
                if overwrite
                else base.on_conflict_do_nothing(index_elements=[MfNav.isin, MfNav.nav_date])
            )
            result = await self.s.execute(stmt)
            n += int(result.rowcount or 0)  # type: ignore[attr-defined]
        return n

    async def latest_navs(self, isins: Iterable[str]) -> dict[str, list[tuple[date, Decimal]]]:
        """The two most recent NAVs per scheme, newest first (for value and day change)."""
        wanted = list(set(isins))
        if not wanted:
            return {}
        ranked = (
            select(
                MfNav.isin,
                MfNav.nav_date,
                MfNav.nav,
                func.row_number()
                .over(partition_by=MfNav.isin, order_by=MfNav.nav_date.desc())
                .label("rn"),
            )
            .where(MfNav.isin.in_(wanted))
            .subquery()
        )
        rows = await self.s.execute(
            select(ranked.c.isin, ranked.c.nav_date, ranked.c.nav)
            .where(ranked.c.rn <= 2)
            .order_by(ranked.c.isin, ranked.c.nav_date.desc())
        )
        out: dict[str, list[tuple[date, Decimal]]] = {}
        for isin, d, nav in rows:
            out.setdefault(isin, []).append((d, nav))
        return out

    async def navs_on(self, isins: Iterable[str], day: date) -> dict[str, Decimal]:
        """Each scheme's NAV on ``day``, or the last one in the week before it."""
        wanted = list(set(isins))
        if not wanted:
            return {}
        rows = await self.s.execute(
            select(MfNav.isin, MfNav.nav)
            .where(
                MfNav.isin.in_(wanted),
                MfNav.nav_date <= day,
                MfNav.nav_date >= date.fromordinal(day.toordinal() - 7),
            )
            .order_by(MfNav.isin, MfNav.nav_date)
        )
        # rows are oldest first, so the last one per scheme wins
        return {str(isin): Decimal(nav) for isin, nav in rows.tuples()}

    async def nav_history(
        self, isins: Iterable[str], since: date | None = None
    ) -> dict[str, list[tuple[date, float]]]:
        wanted = list(set(isins))
        if not wanted:
            return {}
        stmt = select(MfNav.isin, MfNav.nav_date, MfNav.nav).where(MfNav.isin.in_(wanted))
        if since is not None:
            stmt = stmt.where(MfNav.nav_date >= since)
        out: dict[str, list[tuple[date, float]]] = {}
        for isin, d, nav in await self.s.execute(stmt.order_by(MfNav.isin, MfNav.nav_date)):
            out.setdefault(isin, []).append((d, float(nav)))
        return out

    # -------------------------------------------------------------- transactions

    async def insert_transactions(self, rows: Sequence[dict[str, Any]]) -> list[uuid.UUID]:
        ids: list[uuid.UUID] = []
        for i in range(0, len(rows), CHUNK):
            stmt = (
                insert(MfTransaction)
                .values(list(rows[i : i + CHUNK]))
                .on_conflict_do_nothing(constraint="uq_mf_transactions_user_import_hash")
                .returning(MfTransaction.id)
            )
            ids.extend((await self.s.execute(stmt)).scalars())
        return ids

    async def transactions(
        self, user_id: uuid.UUID, isin: str | None = None
    ) -> list[MfTransaction]:
        stmt = select(MfTransaction).where(MfTransaction.user_id == user_id)
        if isin is not None:
            stmt = stmt.where(MfTransaction.isin == isin)
        stmt = stmt.order_by(MfTransaction.txn_date, MfTransaction.created_at)
        return list((await self.s.execute(stmt)).unique().scalars())
