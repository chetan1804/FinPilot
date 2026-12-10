"""Month-end spend forecast.

Blends two explainable signals:
* **pace** — spend so far divided by the share of a month's spend that is usually done by this
  day of the month (median over past months);
* **level** — exponential smoothing (statsmodels Holt) over past monthly totals.

Weight on pace grows as the month progresses. Falls back to a run-rate for short histories.
"""

from __future__ import annotations

import calendar
import statistics
import warnings
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.money import q
from app.ml.types import Txn


@dataclass(frozen=True)
class Forecast:
    month: date
    as_of: date
    spent_to_date: Decimal
    projected_total: Decimal
    low: Decimal
    high: Decimal
    method: str
    pace_projection: Decimal | None
    level_projection: Decimal | None
    pace_weight: float
    days_elapsed: int
    days_in_month: int
    history_months: int
    budget: Decimal | None = None

    @property
    def projected_over_budget(self) -> Decimal | None:
        return None if self.budget is None else q(self.projected_total - self.budget)


def _month_key(d: date) -> date:
    return d.replace(day=1)


def forecast_month_end(
    txns: list[Txn], as_of: date, budget: Decimal | None = None, category: str | None = None
) -> Forecast:
    spend = [t for t in txns if t.is_spend and (category is None or t.category == category)]
    month = _month_key(as_of)
    dim = calendar.monthrange(as_of.year, as_of.month)[1]
    day = as_of.day
    so_far = sum(
        (t.spend for t in spend if _month_key(t.posted_at) == month and t.posted_at <= as_of),
        Decimal(0),
    )

    by_month: dict[date, dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for t in spend:
        m = _month_key(t.posted_at)
        if m < month:
            by_month[m][t.posted_at.day] += t.spend
    history = sorted(by_month)[-12:]
    totals = [sum(by_month[m].values(), Decimal(0)) for m in history]

    if len(history) < 3 or sum(totals) == 0:
        projected = q(so_far / day * dim) if day else so_far
        return Forecast(
            month,
            as_of,
            q(so_far),
            projected,
            q(projected * Decimal("0.8")),
            q(projected * Decimal("1.25")),
            "run_rate",
            projected,
            None,
            1.0,
            day,
            dim,
            len(history),
            budget,
        )

    shares: list[float] = []
    for m, total in zip(history, totals, strict=True):
        if total <= 0:
            continue
        m_dim = calendar.monthrange(m.year, m.month)[1]
        cutoff = round(day / dim * m_dim)
        share = float(sum((v for d, v in by_month[m].items() if d <= cutoff), Decimal(0)) / total)
        shares.append(share)
    share = statistics.median(shares) if shares else day / dim

    level = _holt_forecast([float(t) for t in totals])
    pace = float(so_far) / share if share > 0.02 else None
    weight = min(1.0, max(0.0, share)) if pace is not None else 0.0
    projected_f = weight * (pace or 0.0) + (1 - weight) * level
    projected_f = max(projected_f, float(so_far))

    pace_by_month = [float(so_far) / s for s in shares if s > 0.02]
    spread = statistics.pstdev([float(t) for t in totals]) if len(totals) > 1 else projected_f * 0.2
    if pace_by_month and weight > 0.3:
        spread = min(spread, statistics.pstdev(pace_by_month)) if len(pace_by_month) > 1 else spread
    spread *= 1 - weight * 0.6
    low = max(float(so_far), projected_f - 1.28 * spread)
    high = projected_f + 1.28 * spread
    return Forecast(
        month=month,
        as_of=as_of,
        spent_to_date=q(so_far),
        projected_total=q(Decimal(str(projected_f))),
        low=q(Decimal(str(low))),
        high=q(Decimal(str(high))),
        method="pace+holt",
        pace_projection=q(Decimal(str(pace))) if pace is not None else None,
        level_projection=q(Decimal(str(level))),
        pace_weight=round(weight, 3),
        days_elapsed=day,
        days_in_month=dim,
        history_months=len(history),
        budget=budget,
    )


def _holt_forecast(series: list[float]) -> float:
    from statsmodels.tsa.holtwinters import Holt

    if len(series) < 4:
        return statistics.fmean(series)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = Holt(series, damped_trend=True, initialization_method="estimated").fit()
        value = float(fit.forecast(1)[0])
    lo, hi = min(series) * 0.5, max(series) * 1.5
    return min(max(value, lo), hi)
