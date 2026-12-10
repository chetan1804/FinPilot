"""Deterministic spending analytics. The LLM never does arithmetic; these functions do."""

from __future__ import annotations

import calendar
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import q
from app.db.models import Account, Budget, Category, CategoryKind, Transaction
from app.schemas.analytics import (
    BudgetStatus,
    GroupBy,
    GroupDelta,
    GroupTotal,
    MonthExplanation,
    Period,
    PeriodComparison,
    SpendingSummary,
    TxnBrief,
)

UNCATEGORIZED = "Uncategorized"


def month_bounds(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    return start, start.replace(day=calendar.monthrange(d.year, d.month)[1])


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def pct(new: Decimal, old: Decimal) -> Decimal | None:
    return None if old == 0 else q((new - old) / old * 100)


class AnalyticsService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id

    # ------------------------------------------------------------------ query building

    def _base(
        self,
        start: date,
        end: date,
        direction: str = "debit",
        include_transfers: bool = False,
        category: str | None = None,
        merchant: str | None = None,
    ) -> list[Any]:
        if start > end:
            raise ValidationFailedError("start date is after end date")
        conds: list[Any] = [
            Transaction.user_id == self.user_id,
            Transaction.posted_at.between(start, end),
        ]
        conds.append(Transaction.amount < 0 if direction == "debit" else Transaction.amount > 0)
        if direction == "debit" and not include_transfers:
            conds.append(or_(Category.kind.is_(None), Category.kind == CategoryKind.EXPENSE))
        if category:
            if category.lower() == UNCATEGORIZED.lower():
                conds.append(Transaction.category_id.is_(None))
            else:
                conds.append(func.lower(Category.name) == category.lower())
        if merchant:
            conds.append(Transaction.merchant_norm.ilike(f"%{merchant.lower()}%"))
        return conds

    @staticmethod
    def _key(group_by: GroupBy) -> Any:
        return {
            "category": func.coalesce(Category.name, literal(UNCATEGORIZED)),
            "merchant": func.coalesce(Transaction.merchant_norm, literal("unknown")),
            "month": func.to_char(func.date_trunc("month", Transaction.posted_at), "YYYY-MM"),
            "account": Account.name,
        }[group_by]

    def _grouped(self, group_by: GroupBy, conds: list[Any]) -> Select[Any]:
        key = self._key(group_by).label("key")
        return (
            select(
                key, func.sum(func.abs(Transaction.amount)).label("total"), func.count().label("n")
            )
            .select_from(Transaction)
            .outerjoin(Category, Category.id == Transaction.category_id)
            .join(Account, Account.id == Transaction.account_id)
            .where(and_(*conds))
            .group_by(key)
        )

    # ------------------------------------------------------------------ public API

    async def spending_summary(
        self,
        start: date,
        end: date,
        group_by: GroupBy = "category",
        direction: str = "debit",
        category: str | None = None,
        merchant: str | None = None,
        top_n: int = 10,
        include_transfers: bool = False,
    ) -> SpendingSummary:
        conds = self._base(start, end, direction, include_transfers, category, merchant)
        rows = (await self.s.execute(self._grouped(group_by, conds))).all()
        total = sum((Decimal(r.total) for r in rows), Decimal(0))
        count = sum(int(r.n) for r in rows)
        ordered = sorted(
            rows, key=lambda r: (r.key,) if group_by == "month" else (-Decimal(r.total), r.key)
        )
        groups = [
            GroupTotal(
                key=r.key,
                total=q(Decimal(r.total)),
                count=int(r.n),
                share_pct=q(Decimal(r.total) / total * 100) if total else Decimal(0),
            )
            for r in ordered
        ]
        if group_by != "month":
            groups = groups[:top_n]
        top_ids = (
            (
                await self.s.execute(
                    select(Transaction.id)
                    .outerjoin(Category, Category.id == Transaction.category_id)
                    .join(Account, Account.id == Transaction.account_id)
                    .where(and_(*conds))
                    .order_by(func.abs(Transaction.amount).desc())
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        filters = {k: v for k, v in (("category", category), ("merchant", merchant)) if v}
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        return SpendingSummary(
            period=Period(start=start, end=end),
            group_by=group_by,
            direction="credit" if direction == "credit" else "debit",
            total=q(total),
            transaction_count=count,
            months_in_period=months,
            monthly_average=q(total / months),
            groups=groups,
            filters=filters,
            top_transaction_ids=list(top_ids),
        )

    async def compare_periods(
        self,
        a_start: date,
        a_end: date,
        b_start: date,
        b_end: date,
        group_by: GroupBy = "category",
        category: str | None = None,
        merchant: str | None = None,
        top_n: int = 12,
    ) -> PeriodComparison:
        """Period A is the reference (usually the earlier one); deltas are B - A."""
        a = await self.spending_summary(
            a_start, a_end, group_by, category=category, merchant=merchant, top_n=1000
        )
        b = await self.spending_summary(
            b_start, b_end, group_by, category=category, merchant=merchant, top_n=1000
        )
        ta = {g.key: g.total for g in a.groups}
        tb = {g.key: g.total for g in b.groups}
        deltas = [
            GroupDelta(
                key=k,
                total_a=ta.get(k, Decimal(0)),
                total_b=tb.get(k, Decimal(0)),
                delta=q(tb.get(k, Decimal(0)) - ta.get(k, Decimal(0))),
                delta_pct=pct(tb.get(k, Decimal(0)), ta.get(k, Decimal(0))),
            )
            for k in set(ta) | set(tb)
        ]
        deltas.sort(key=lambda d: (-abs(d.delta), d.key))
        filters = {k: v for k, v in (("category", category), ("merchant", merchant)) if v}
        return PeriodComparison(
            period_a=a.period,
            period_b=b.period,
            group_by=group_by,
            total_a=a.total,
            total_b=b.total,
            delta=q(b.total - a.total),
            delta_pct=pct(b.total, a.total),
            groups=deltas[:top_n],
            filters=filters,
        )

    async def explain_month(self, month: date, baseline_months: int = 3) -> MonthExplanation:
        start, end = month_bounds(month)
        base_start = add_months(start, -baseline_months)
        base_end = start - timedelta(days=1)
        current = await self.spending_summary(start, end, "category", top_n=1000)
        base = await self.spending_summary(base_start, base_end, "category", top_n=1000)
        months = [add_months(start, -i) for i in range(baseline_months, 0, -1)]
        avg = {g.key: q(g.total / baseline_months) for g in base.groups}
        cur = {g.key: g.total for g in current.groups}
        deltas = [
            GroupDelta(
                key=k,
                total_a=avg.get(k, Decimal(0)),
                total_b=cur.get(k, Decimal(0)),
                delta=q(cur.get(k, Decimal(0)) - avg.get(k, Decimal(0))),
                delta_pct=pct(cur.get(k, Decimal(0)), avg.get(k, Decimal(0))),
            )
            for k in set(cur) | set(avg)
        ]
        deltas.sort(key=lambda d: (-d.delta, d.key))
        baseline_avg = q(base.total / baseline_months)
        largest = await self.largest_transactions(start, end, 6)
        return MonthExplanation(
            month=start,
            total=current.total,
            baseline_months=months,
            baseline_average=baseline_avg,
            delta=q(current.total - baseline_avg),
            delta_pct=pct(current.total, baseline_avg),
            category_deltas=deltas[:8],
            largest_transactions=largest,
        )

    async def largest_transactions(
        self, start: date, end: date, limit: int = 10, category: str | None = None
    ) -> list[TxnBrief]:
        conds = self._base(start, end, "debit", False, category)
        stmt = (
            select(
                Transaction.id,
                Transaction.posted_at,
                Transaction.amount,
                Transaction.merchant_norm,
                Transaction.description_raw,
                Category.name,
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .join(Account, Account.id == Transaction.account_id)
            .where(and_(*conds))
            .order_by(Transaction.amount.asc())
            .limit(limit)
        )
        return [
            TxnBrief(
                id=r[0], posted_at=r[1], amount=r[2], merchant=r[3], description=r[4], category=r[5]
            )
            for r in (await self.s.execute(stmt)).all()
        ]

    async def budget_status(self, as_of: date) -> list[BudgetStatus]:
        budgets = list(
            (
                await self.s.execute(
                    select(Budget).where(Budget.user_id == self.user_id).order_by(Budget.created_at)
                )
            )
            .unique()
            .scalars()
        )
        out: list[BudgetStatus] = []
        for b in budgets:
            if b.starts_on > as_of:
                continue
            start, end = self._budget_period(b.period, as_of)
            cat_name = b.category.name if b.category else None
            spent_row = (
                await self.s.execute(
                    select(func.coalesce(func.sum(func.abs(Transaction.amount)), 0))
                    .outerjoin(Category, Category.id == Transaction.category_id)
                    .where(and_(*self._base(start, min(end, as_of), "debit", False, cat_name)))
                )
            ).scalar_one()
            spent = q(Decimal(spent_row))
            out.append(
                BudgetStatus(
                    budget_id=b.id,
                    category=cat_name or "Overall",
                    period=b.period,
                    limit=b.amount,
                    spent=spent,
                    remaining=q(b.amount - spent),
                    used_pct=q(spent / b.amount * 100),
                    period_start=start,
                    period_end=end,
                )
            )
        return out

    @staticmethod
    def _budget_period(period: str, as_of: date) -> tuple[date, date]:
        if period == "weekly":
            start = as_of - timedelta(days=as_of.weekday())
            return start, start + timedelta(days=6)
        if period == "yearly":
            return date(as_of.year, 1, 1), date(as_of.year, 12, 31)
        return month_bounds(as_of)

    async def transaction_briefs(self, ids: list[uuid.UUID]) -> list[TxnBrief]:
        if not ids:
            return []
        stmt = (
            select(
                Transaction.id,
                Transaction.posted_at,
                Transaction.amount,
                Transaction.merchant_norm,
                Transaction.description_raw,
                Category.name,
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .where(Transaction.user_id == self.user_id, Transaction.id.in_(ids))
        )
        rows = (await self.s.execute(stmt)).all()
        if not rows:
            raise NotFoundError("no such transactions")
        return [
            TxnBrief(
                id=r[0], posted_at=r[1], amount=r[2], merchant=r[3], description=r[4], category=r[5]
            )
            for r in rows
        ]
