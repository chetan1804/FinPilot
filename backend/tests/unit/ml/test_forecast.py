from __future__ import annotations

import calendar
import uuid
from datetime import date
from decimal import Decimal

from app.ml.forecast import forecast_month_end
from app.ml.types import Txn


def _actual(txns: list[Txn], y: int, m: int) -> Decimal:
    return sum(
        (t.spend for t in txns if t.is_spend and (t.posted_at.year, t.posted_at.month) == (y, m)),
        Decimal(0),
    )


def test_backtest_mid_month_error_is_bounded(asha: list[Txn], rohan: list[Txn]) -> None:
    errors = []
    for txns in (asha, rohan):
        for y, m in [(2026, 6), (2026, 7), (2026, 8), (2026, 9), (2026, 11)]:
            as_of = date(y, m, 15)
            history = [t for t in txns if t.posted_at <= as_of]
            f = forecast_month_end(history, as_of)
            actual = _actual(txns, y, m)
            errors.append(abs(f.projected_total - actual) / actual)
    mape = sum(errors) / len(errors)
    assert mape < Decimal("0.15"), mape


def test_projection_never_below_spent(asha: list[Txn]) -> None:
    f = forecast_month_end(asha, date(2026, 11, 28))
    assert f.projected_total >= f.spent_to_date
    assert f.low <= f.projected_total <= f.high


def test_late_month_trusts_pace(asha: list[Txn]) -> None:
    f = forecast_month_end(
        [t for t in asha if t.posted_at <= date(2026, 11, 29)], date(2026, 11, 29)
    )
    assert f.pace_weight > 0.8


def test_budget_overrun_reported(asha: list[Txn]) -> None:
    f = forecast_month_end(
        asha, date(2026, 11, 20), budget=Decimal("1000"), category="Food & Dining"
    )
    assert f.projected_over_budget is not None and f.projected_over_budget > 0


def test_short_history_uses_run_rate() -> None:
    txns = [Txn(uuid.uuid4(), date(2026, 12, d), Decimal("-100"), "x", "x") for d in range(1, 11)]
    f = forecast_month_end(txns, date(2026, 12, 10))
    assert f.method == "run_rate"
    assert f.projected_total == Decimal("100") * calendar.monthrange(2026, 12)[1]
