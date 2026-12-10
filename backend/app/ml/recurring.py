"""Deterministic recurring-payment and subscription detection.

Groups debits by normalised merchant, checks for a regular cadence (median gap close to a known
period, with consistent gaps) and clusters amounts. Price changes are reported when the amount
steps to a new level and stays there.
"""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from app.core.money import q
from app.ml.types import Txn

CADENCES: dict[str, tuple[int, int]] = {  # name -> (period days, tolerance days)
    "weekly": (7, 2),
    "biweekly": (14, 3),
    "monthly": (30, 4),
    "quarterly": (91, 10),
    "yearly": (365, 20),
}
MONTHLY_FACTOR = {
    "weekly": Decimal("4.33"),
    "biweekly": Decimal("2.17"),
    "monthly": Decimal(1),
    "quarterly": Decimal(1) / 3,
    "yearly": Decimal(1) / 12,
}
SUBSCRIPTION_CATEGORIES = {"Subscriptions"}
FIXED_AMOUNT_CV = 0.08
PRICE_CHANGE_MIN = Decimal("0.03")


@dataclass(frozen=True)
class PriceChange:
    effective: date
    old_amount: Decimal
    new_amount: Decimal

    @property
    def change_pct(self) -> Decimal:
        return q((self.new_amount - self.old_amount) / self.old_amount * 100)


@dataclass
class RecurringSeries:
    merchant: str
    cadence: str
    category: str | None
    amount: Decimal  # latest typical amount
    average_amount: Decimal
    fixed_amount: bool
    is_subscription: bool
    count: int
    first_seen: date
    last_seen: date
    next_expected: date
    active: bool
    monthly_cost: Decimal
    transaction_ids: list[uuid.UUID] = field(default_factory=list)
    price_changes: list[PriceChange] = field(default_factory=list)


def _cadence(gaps: list[int]) -> str | None:
    if not gaps:
        return None
    median = statistics.median(gaps)
    for name, (period, tol) in CADENCES.items():
        if abs(median - period) <= tol:
            within = sum(1 for g in gaps if abs(g - period) <= tol * 2)
            if within / len(gaps) >= 0.75:
                return name
    return None


def _stable(values: list[Decimal]) -> bool:
    mean = statistics.fmean(float(v) for v in values)
    return mean > 0 and statistics.pstdev(float(v) for v in values) / mean <= FIXED_AMOUNT_CV


def _price_changes(amounts: list[Decimal], dates: list[date]) -> list[PriceChange]:
    """Steps between two stable levels: the amount was steady before the change and stays at the
    new level for every later occurrence (at least two)."""
    changes: list[PriceChange] = []
    level = amounts[0]
    start = 0
    for i in range(1, len(amounts)):
        if not _stable(amounts[start:i]):
            return []
        delta = abs(amounts[i] - level) / level
        if delta >= PRICE_CHANGE_MIN:
            rest = amounts[i:]
            if len(rest) >= 2 and all(
                abs(a - amounts[i]) / amounts[i] < PRICE_CHANGE_MIN for a in rest
            ):
                changes.append(PriceChange(dates[i], level, amounts[i]))
                level = amounts[i]
                start = i
    return changes


def detect_recurring(
    txns: list[Txn], as_of: date, min_occurrences: int = 3
) -> list[RecurringSeries]:
    groups: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        if t.amount < 0 and t.merchant:
            groups[t.merchant].append(t)

    series: list[RecurringSeries] = []
    for merchant, items in groups.items():
        if len(items) < min_occurrences:
            continue
        items.sort(key=lambda t: t.posted_at)
        # collapse same-day duplicates so a double charge doesn't break the cadence
        dedup: list[Txn] = []
        for t in items:
            if dedup and dedup[-1].posted_at == t.posted_at and dedup[-1].amount == t.amount:
                continue
            dedup.append(t)
        dates = [t.posted_at for t in dedup]
        gaps = [(b - a).days for a, b in pairwise(dates)]
        cadence = _cadence(gaps)
        if cadence is None:
            continue
        amounts = [t.spend for t in dedup]
        mean = statistics.fmean(float(a) for a in amounts)
        cv = statistics.pstdev(float(a) for a in amounts) / mean if mean else 1.0
        changes = _price_changes(amounts, dates)
        fixed = cv <= FIXED_AMOUNT_CV or (
            bool(changes)
            and all(
                abs(a - amounts[-1]) / amounts[-1] < PRICE_CHANGE_MIN
                for a in amounts[amounts.index(changes[-1].new_amount) :]
            )
        )
        period, tol = CADENCES[cadence]
        next_expected = dates[-1] + timedelta(days=period)
        active = (as_of - dates[-1]).days <= period + tol * 2
        category = dedup[-1].category
        latest = amounts[-1] if fixed else q(Decimal(statistics.median(amounts[-3:])))
        series.append(
            RecurringSeries(
                merchant=merchant,
                cadence=cadence,
                category=category,
                amount=q(latest),
                average_amount=q(Decimal(str(mean))),
                fixed_amount=fixed,
                is_subscription=fixed
                and (
                    category in SUBSCRIPTION_CATEGORIES
                    or (category is None and cadence in ("monthly", "yearly") and latest < 5000)
                ),
                count=len(dedup),
                first_seen=dates[0],
                last_seen=dates[-1],
                next_expected=next_expected,
                active=active,
                monthly_cost=q(latest * MONTHLY_FACTOR[cadence]),
                transaction_ids=[t.id for t in items],
                price_changes=changes if fixed else [],
            )
        )
    series.sort(key=lambda s: (-s.monthly_cost, s.merchant))
    return series
