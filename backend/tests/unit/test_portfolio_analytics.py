"""Portfolio maths: XIRR, FIFO cost basis, SIP detection, valuation helpers, classification."""

from __future__ import annotations

from datetime import date

import pytest

from app.portfolio.analytics import (
    Txn,
    asset_class,
    detect_sip,
    month_ends,
    nav_on,
    net_invested_on,
    plan_of,
    replay,
    scheme_cashflows,
    units_on,
    xirr,
)


def buy(d: date, amount: float, nav: float, kind: str = "purchase") -> Txn:
    return Txn(d, kind, amount, amount / nav, nav)


def sell(d: date, amount: float, nav: float) -> Txn:
    return Txn(d, "redemption", amount, -amount / nav, nav)


# ------------------------------------------------------------------ XIRR


def test_xirr_one_year_ten_percent() -> None:
    r = xirr([(date(2025, 1, 1), -1000), (date(2026, 1, 1), 1100)])
    assert r == pytest.approx(0.10, abs=1e-6)


def test_xirr_matches_closed_form_over_leap_year() -> None:
    r = xirr([(date(2024, 1, 1), -1000), (date(2025, 1, 1), 1100)])  # 366 days
    assert r == pytest.approx(1.1 ** (365 / 366) - 1, abs=1e-6)


def test_xirr_monthly_sip_at_twelve_percent_effective() -> None:
    # 12 monthly instalments of 1000 grown at exactly 12% a year to the valuation date
    start = date(2025, 1, 1)
    end = date(2026, 1, 1)
    flows = []
    value = 0.0
    for k in range(12):
        d = date(2025, k + 1, 1)
        flows.append((d, -1000.0))
        value += 1000 * 1.12 ** ((end - d).days / 365)
    flows.append((end, value))
    assert xirr(flows) == pytest.approx(0.12, abs=1e-6)
    assert start < end


def test_xirr_negative_return() -> None:
    r = xirr([(date(2025, 1, 1), -1000), (date(2026, 1, 1), 800)])
    assert r == pytest.approx(-0.2, abs=1e-6)


@pytest.mark.parametrize(
    "flows",
    [
        [],
        [(date(2025, 1, 1), -1000)],
        [(date(2025, 1, 1), 1000), (date(2026, 1, 1), 50)],
    ],
)
def test_xirr_none_without_sign_change(flows: list[tuple[date, float]]) -> None:
    assert xirr(flows) is None


def test_xirr_extreme_gain_falls_back_to_bisection() -> None:
    r = xirr([(date(2026, 1, 1), -100), (date(2026, 2, 1), 1000)])
    assert r is not None and r > 100  # annualised from a 10x month


# ------------------------------------------------------------------ FIFO


def test_replay_fifo_realised_gain_and_remaining_cost() -> None:
    txns = [
        buy(date(2025, 1, 1), 1000, 10),  # 100 units @ 10
        buy(date(2025, 6, 1), 1000, 20),  # 50 units @ 20
        sell(date(2025, 9, 1), 3000, 25),  # 120 units: 100 @10 + 20 @20 = cost 1400
    ]
    pos = replay(txns)
    assert pos.units == pytest.approx(30)
    assert pos.cost == pytest.approx(600)  # 30 units @ 20
    assert pos.realised_gain == pytest.approx(3000 - 1400)
    assert pos.invested_total == 2000
    assert pos.withdrawn_total == 3000
    assert pos.first_date == date(2025, 1, 1)


def test_replay_same_day_buy_then_sell_is_ordered() -> None:
    d = date(2025, 3, 3)
    pos = replay([sell(d, 500, 10), buy(d, 1000, 10)])
    assert pos.units == pytest.approx(50)
    assert pos.unmatched_units == 0


def test_replay_unmatched_sale_books_no_gain() -> None:
    pos = replay([sell(date(2025, 1, 1), 500, 10)])
    assert pos.units == 0
    assert pos.unmatched_units == pytest.approx(50)
    assert pos.realised_gain == pytest.approx(0)


def test_replay_full_exit_zeroes_position() -> None:
    pos = replay([buy(date(2025, 1, 1), 1000, 10), sell(date(2025, 2, 1), 1200, 12)])
    assert pos.units == 0 and pos.cost == 0
    assert pos.realised_gain == pytest.approx(200)
    assert pos.avg_holding_days(date(2025, 3, 1)) == 0


def test_dividend_payout_and_reinvest() -> None:
    txns = [
        buy(date(2025, 1, 1), 1000, 10),
        Txn(date(2025, 6, 1), "dividend_reinvest", 50, 5, 10),
        Txn(date(2025, 7, 1), "dividend_payout", 30, 0, 10),
    ]
    pos = replay(txns)
    assert pos.units == pytest.approx(105)
    assert pos.realised_gain == pytest.approx(30)
    flows = scheme_cashflows(txns, 1100, date(2026, 1, 1))
    assert flows == [
        (date(2025, 1, 1), -1000),
        (date(2025, 7, 1), 30),
        (date(2026, 1, 1), 1100),
    ]


def test_holding_period_helpers() -> None:
    pos = replay([buy(date(2024, 1, 1), 1000, 10), buy(date(2025, 6, 1), 1000, 10)])
    as_of = date(2025, 7, 1)
    assert pos.units_held_longer_than(as_of, 365) == pytest.approx(100)
    assert pos.avg_holding_days(as_of) == round(((as_of - date(2024, 1, 1)).days + 30) / 2)


# ------------------------------------------------------------------ SIPs


def _monthly(n: int, amount: float = 5000, day: int = 7, kind: str = "purchase") -> list[Txn]:
    return [buy(date(2025, m + 1, day), amount, 10 + m, kind) for m in range(n)]


def test_detect_sip_from_regular_purchases() -> None:
    sip = detect_sip(_monthly(6), as_of=date(2025, 7, 1))
    assert sip is not None
    assert sip.amount == 5000 and sip.day_of_month == 7 and sip.instalments == 6
    assert sip.start == date(2025, 1, 7) and sip.active


def test_detect_sip_marked_by_statement() -> None:
    sip = detect_sip(_monthly(2, kind="sip"), as_of=date(2025, 3, 1))
    assert sip is not None and sip.instalments == 2


def test_detect_sip_inactive_after_a_gap() -> None:
    sip = detect_sip(_monthly(4), as_of=date(2025, 8, 1))
    assert sip is not None and not sip.active


def test_detect_sip_ignores_irregular_lumpsums() -> None:
    txns = [buy(date(2025, 1, 5), 10_000, 10), buy(date(2025, 5, 9), 50_000, 11)]
    assert detect_sip(txns, date(2025, 6, 1)) is None
    assert detect_sip([], date(2025, 6, 1)) is None


def test_detect_sip_uses_latest_run_and_tolerates_topups() -> None:
    old = _monthly(3, amount=2000)
    new = [buy(date(2025, m, 7), 5000, 10) for m in (6, 7, 8)]
    topup = [buy(date(2025, 7, 20), 25_000, 10)]
    sip = detect_sip([*old, *new, *topup], as_of=date(2025, 8, 20))
    assert sip is not None and sip.amount == 5000 and sip.instalments == 3


# ------------------------------------------------------------------ valuation helpers


def test_month_ends_and_nav_lookup() -> None:
    assert month_ends(date(2025, 11, 15), date(2026, 2, 10)) == [
        date(2025, 11, 30),
        date(2025, 12, 31),
        date(2026, 1, 31),
        date(2026, 2, 10),
    ]
    history = [(date(2025, 1, 1), 10.0), (date(2025, 2, 1), 11.0)]
    assert nav_on(history, date(2024, 12, 31)) is None
    assert nav_on(history, date(2025, 1, 15)) == 10.0
    assert nav_on(history, date(2025, 3, 1)) == 11.0


def test_units_and_net_invested_on_a_date() -> None:
    txns = [buy(date(2025, 1, 1), 1000, 10), sell(date(2025, 3, 1), 550, 11)]
    assert units_on(txns, date(2025, 2, 1)) == pytest.approx(100)
    assert units_on(txns, date(2025, 3, 1)) == pytest.approx(50)
    assert net_invested_on(txns, date(2025, 3, 1)) == pytest.approx(450)


@pytest.mark.parametrize(
    ("category", "name", "expected"),
    [
        ("Equity Scheme - Large Cap Fund", "", "equity"),
        ("Debt Scheme - Medium Duration Fund", "", "debt"),
        ("Hybrid Scheme - Aggressive Hybrid Fund", "", "hybrid"),
        ("Other Scheme - FoF Domestic", "Some Gold Fund of Fund", "gold"),
        ("Other Scheme - Index Funds", "", "equity"),
        (None, "XYZ Liquid Fund - Growth", "debt"),
        (None, "Mystery Scheme", "other"),
    ],
)
def test_asset_class(category: str | None, name: str, expected: str) -> None:
    assert asset_class(category, name) == expected


def test_plan_of() -> None:
    assert plan_of("ABC Fund - Direct Plan - Growth") == "direct"
    assert plan_of("ABC Fund - Regular Plan") == "regular"
    assert plan_of("ABC Fund") is None
