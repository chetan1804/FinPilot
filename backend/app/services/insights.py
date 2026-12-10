"""Subscriptions, anomalies and forecasts: ML modules over the user's transactions."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import q
from app.db.models import Category, Transaction
from app.ml.anomalies import detect_anomalies
from app.ml.forecast import forecast_month_end
from app.ml.recurring import RecurringSeries, detect_recurring
from app.ml.types import Txn
from app.schemas.analytics import (
    AnomalyOut,
    AnomalyReport,
    ForecastOut,
    SubscriptionOut,
    SubscriptionReport,
)
from app.services.analytics import AnalyticsService

HISTORY_DAYS = 400


class InsightsService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id

    async def history(self, as_of: date, days: int = HISTORY_DAYS) -> list[Txn]:
        stmt = (
            select(
                Transaction.id,
                Transaction.posted_at,
                Transaction.amount,
                Transaction.merchant_norm,
                Transaction.description_raw,
                Category.name,
                func.coalesce(cast(Category.kind, String), "expense"),
            )
            .outerjoin(Category, Category.id == Transaction.category_id)
            .where(
                Transaction.user_id == self.user_id,
                Transaction.posted_at.between(as_of - timedelta(days=days), as_of),
            )
            .order_by(Transaction.posted_at)
        )
        return [
            Txn(
                id=r[0],
                posted_at=r[1],
                amount=r[2],
                merchant=r[3] or "",
                description=r[4],
                category=r[5],
                category_kind=str(r[6]),
            )
            for r in (await self.s.execute(stmt)).all()
        ]

    @staticmethod
    def _sub_out(s: RecurringSeries) -> SubscriptionOut:
        return SubscriptionOut(
            merchant=s.merchant,
            category=s.category,
            cadence=s.cadence,
            amount=s.amount,
            monthly_cost=s.monthly_cost,
            active=s.active,
            last_charged=s.last_seen,
            next_expected=s.next_expected,
            occurrences=s.count,
            price_changes=[
                {
                    "effective": c.effective.isoformat(),
                    "old_amount": str(c.old_amount),
                    "new_amount": str(c.new_amount),
                    "change_pct": str(c.change_pct),
                }
                for c in s.price_changes
            ],
            transaction_ids=s.transaction_ids[-6:],
        )

    async def subscriptions(
        self, as_of: date, include_inactive: bool = False
    ) -> SubscriptionReport:
        series = detect_recurring(await self.history(as_of), as_of)
        subs = [s for s in series if s.is_subscription and (s.active or include_inactive)]
        others = [s for s in series if not s.is_subscription and s.active]
        return SubscriptionReport(
            as_of=as_of,
            subscriptions=[self._sub_out(s) for s in subs],
            total_monthly_cost=q(sum((s.monthly_cost for s in subs if s.active), Decimal(0))),
            recurring_bills_not_subscriptions=[self._sub_out(s) for s in others],
        )

    async def anomalies(self, as_of: date, since: date | None = None) -> AnomalyReport:
        found = detect_anomalies(await self.history(as_of), since=since)
        return AnomalyReport(
            since=since,
            anomalies=[
                AnomalyOut(
                    kind=a.kind,
                    posted_at=a.posted_at,
                    merchant=a.merchant,
                    category=a.category,
                    amount=a.amount,
                    baseline=a.baseline,
                    score=a.score,
                    reason=a.reason,
                    transaction_ids=a.transaction_ids,
                )
                for a in found
            ],
        )

    async def forecast(self, as_of: date, category: str | None = None) -> ForecastOut:
        budget: Decimal | None = None
        statuses = await AnalyticsService(self.s, self.user_id).budget_status(as_of)
        for st in statuses:
            if st.period == "monthly" and (st.category == (category or "Overall")):
                budget = st.limit
        f = forecast_month_end(await self.history(as_of), as_of, budget=budget, category=category)
        return ForecastOut(
            month=f.month,
            as_of=f.as_of,
            category=category,
            spent_to_date=f.spent_to_date,
            projected_total=f.projected_total,
            low=f.low,
            high=f.high,
            method=f.method,
            budget=budget,
            projected_over_budget=f.projected_over_budget,
            history_months=f.history_months,
        )
