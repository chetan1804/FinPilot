"""Net worth (ADR-0020): what the user owns minus what they owe, today and month by month.

Mutual funds come live from the portfolio. Everything else is a NetWorthItem valued from its
as_of date by ``app.networth.valuation``. Each status read stores this month's snapshot, so the
trend line builds itself as the user comes back.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError, ValidationFailedError
from app.db.models import NetWorthItem
from app.networth.valuation import (
    ASSET_KINDS,
    CLASS_LABELS,
    LIABILITY_KINDS,
    Item,
    months_to_close,
    value_on,
)
from app.repositories.finance import AccountRepository
from app.repositories.networth import NetWorthRepository
from app.repositories.users import UserRepository
from app.schemas.networth import (
    ClassSlice,
    NetWorthItemIn,
    NetWorthLine,
    NetWorthStatus,
    TrendPoint,
)
from app.services.portfolio import PortfolioService


def r0(value: float | Decimal) -> Decimal:
    return Decimal(round(float(value)))


def _pct(part: float, whole: float) -> Decimal | None:
    return Decimal(str(round(part / whole * 100, 1))) if whole else None


def month_back(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:])
    k = y * 12 + (m - 1) - n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


class NetWorthService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = NetWorthRepository(session)

    async def _item_lines(self, on: date) -> list[NetWorthLine]:
        items = await self.repo.items(self.user_id)
        linked = {i.account_id: i.as_of for i in items if i.account_id is not None}
        flows = await self.repo.flows_after(self.user_id, list(linked), linked, on)
        lines: list[NetWorthLine] = []
        for it in items:
            item = Item(
                side="asset" if it.side == "asset" else "liability",
                kind=it.kind,
                amount=float(it.amount),
                as_of=it.as_of,
                rate_pct=float(it.rate_pct) if it.rate_pct is not None else None,
                emi=float(it.emi) if it.emi is not None else None,
            )
            flow = float(flows.get(it.account_id, 0)) if it.account_id else 0.0
            v = value_on(item, on, flow)
            if it.side == "asset":
                label, cls = ASSET_KINDS.get(it.kind, ("Other asset", "other"))
                months_left = None
            else:
                label, cls = LIABILITY_KINDS.get(it.kind, "Other loan"), None
                months_left = (
                    months_to_close(v.value, item.rate_pct, item.emi)
                    if item.rate_pct is not None and item.emi
                    else None
                )
            lines.append(
                NetWorthLine(
                    id=it.id,
                    side=item.side,
                    kind=it.kind,
                    kind_label=label,
                    name=it.name,
                    asset_class=cls,
                    value=r0(max(v.value, 0.0) if it.side == "liability" else v.value),
                    entered=r0(it.amount),
                    as_of=it.as_of,
                    rate_pct=it.rate_pct,
                    emi=r0(it.emi) if it.emi is not None else None,
                    emi_day=it.emi_day,
                    account_id=it.account_id,
                    method=v.method,
                    months_left=months_left,
                )
            )
        return lines

    async def totals_at(self, on: date, mf_value: Decimal) -> tuple[Decimal, Decimal]:
        """Assets and liabilities on a past day, given the funds' value then (for back-filling
        snapshots from the portfolio's monthly history)."""
        lines = await self._item_lines(on)
        assets = mf_value + sum((ln.value for ln in lines if ln.side == "asset"), Decimal(0))
        return assets, sum((ln.value for ln in lines if ln.side == "liability"), Decimal(0))

    async def _lines(self, on: date) -> tuple[list[NetWorthLine], Decimal, list[ClassSlice]]:
        lines = await self._item_lines(on)
        summary = await PortfolioService(self.s, self.user_id).summary()
        mf_value = summary.current_value
        mf_slices = [
            ClassSlice(key=a.key, label=CLASS_LABELS.get(a.key, a.key.title()), value=a.value,
                       pct=Decimal(0))
            for a in summary.allocation_by_asset
        ]  # fmt: skip
        if mf_value > 0:
            lines.insert(
                0,
                NetWorthLine(
                    id=None,
                    side="asset",
                    kind="mutual_funds",
                    kind_label="Mutual funds",
                    name=f"{summary.holdings_count} fund(s)",
                    asset_class=None,
                    value=mf_value,
                    entered=None,
                    as_of=summary.as_of,
                    method="latest NAV, from your portfolio",
                ),
            )
        return lines, mf_value, mf_slices

    async def status(self) -> NetWorthStatus:
        on = today()
        lines, mf_value, mf_slices = await self._lines(on)
        assets = sum((ln.value for ln in lines if ln.side == "asset"), Decimal(0))
        liabilities = sum((ln.value for ln in lines if ln.side == "liability"), Decimal(0))
        net = assets - liabilities

        by_class: dict[str, Decimal] = defaultdict(Decimal)
        for sl in mf_slices:
            by_class[sl.key] += sl.value
        for ln in lines:
            if ln.side == "asset" and ln.asset_class:
                by_class[ln.asset_class] += ln.value
        allocation = [
            ClassSlice(key=k, label=CLASS_LABELS.get(k, k.title()), value=v,
                       pct=_pct(float(v), float(assets)) or Decimal(0))
            for k, v in sorted(by_class.items(), key=lambda kv: -kv[1])
            if v > 0
        ]  # fmt: skip

        month = on.isoformat()[:7]
        if lines:
            await self.repo.save_snapshot(self.user_id, month, assets, liabilities)
        snaps = await self.repo.snapshots(self.user_id)
        trend = [
            TrendPoint(month=s.month, assets=r0(s.assets), liabilities=r0(s.liabilities),
                       net_worth=r0(s.assets - s.liabilities))
            for s in snaps
            if s.month >= month_back(month, 24)
        ]  # fmt: skip
        if lines and not any(t.month == month for t in trend):
            trend.append(TrendPoint(month=month, assets=assets, liabilities=liabilities,
                                    net_worth=net))  # fmt: skip
        year_ago = next((t for t in trend if t.month == month_back(month, 12)), None)
        change = net - year_ago.net_worth if year_ago else None

        notes = [
            "mutual funds use the latest NAV stored; other items are valued from the amount and "
            "date you gave",
            "FD interest compounds quarterly, PPF and EPF yearly at the rate you gave; loans fall "
            "by one EMI a month",
        ]
        if any(ln.kind == "bank" and ln.account_id is None for ln in lines):
            notes.append("bank balances not linked to an account stay as you entered them")
        if not lines:
            notes.append("add what you own and owe to see your net worth")
        emi = sum((ln.emi or Decimal(0) for ln in lines if ln.side == "liability"), Decimal(0))
        return NetWorthStatus(
            as_of=on,
            net_worth=net,
            assets=assets,
            liabilities=liabilities,
            mutual_funds=mf_value,
            change_12m=change,
            change_12m_pct=(
                _pct(float(change), abs(float(year_ago.net_worth)))
                if change is not None and year_ago
                else None
            ),
            debt_to_assets_pct=_pct(float(liabilities), float(assets)) if liabilities else None,
            monthly_emi=emi,
            lines=lines,
            allocation=allocation,
            trend=trend,
            notes=notes,
        )

    async def _check(self, body: NetWorthItemIn) -> date:
        accounts = AccountRepository(self.s)
        if (
            body.account_id is not None
            and await accounts.get(self.user_id, body.account_id) is None
        ):
            raise NotFoundError("account not found")
        as_of = body.as_of or today()
        if as_of > today():
            raise ValidationFailedError("as_of can't be in the future")
        return as_of

    async def _line(self, item_id: uuid.UUID) -> NetWorthLine:
        await UserRepository(self.s).bump_data_version(self.user_id)
        lines, _, _ = await self._lines(today())
        return next(ln for ln in lines if ln.id == item_id)

    async def add(self, body: NetWorthItemIn) -> NetWorthLine:
        as_of = await self._check(body)
        item = await self.repo.add(
            NetWorthItem(
                user_id=self.user_id,
                side=body.side,
                kind=body.kind,
                name=body.name.strip(),
                amount=body.amount,
                as_of=as_of,
                rate_pct=body.rate_pct,
                emi=body.emi,
                emi_day=body.emi_day,
                account_id=body.account_id,
            )
        )
        return await self._line(item.id)

    async def update(self, item_id: uuid.UUID, body: NetWorthItemIn) -> NetWorthLine:
        """Replace an item's details, e.g. a fresh balance and date, or a changed EMI."""
        item = await self.repo.get(self.user_id, item_id)
        if item is None:
            raise NotFoundError("net worth item not found")
        item.as_of = await self._check(body)
        item.side, item.kind, item.name = body.side, body.kind, body.name.strip()
        item.amount, item.rate_pct, item.emi = body.amount, body.rate_pct, body.emi
        item.emi_day = body.emi_day
        item.account_id = body.account_id
        await self.s.flush()
        return await self._line(item.id)

    async def delete(self, item_id: uuid.UUID) -> None:
        if not await self.repo.delete(self.user_id, item_id):
            raise NotFoundError("net worth item not found")
        await UserRepository(self.s).bump_data_version(self.user_id)
