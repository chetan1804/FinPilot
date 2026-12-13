"""Capital gains rules and tax harvesting (ADR-0018)."""

from __future__ import annotations

from datetime import date

import pytest

from app.portfolio.analytics import Txn
from app.portfolio.tax import (
    LotView,
    Realised,
    add_months,
    classify,
    compute_gains,
    fifo,
    fy_bounds,
    fy_of,
    grandfather,
    group_by_fund,
    harvest_plan,
    is_long_term,
    long_term_from,
    lot_views,
    ltcg_exemption,
    period_index,
    quarterly,
    rate_pct,
    realised_equity_ltcg,
    schedule_112a,
    tax_class,
)

D = date


def buy(d: date, units: float, nav: float) -> Txn:
    return Txn(d, "purchase", units * nav, units, nav)


def sell(d: date, units: float, nav: float) -> Txn:
    return Txn(d, "redemption", units * nav, -units, nav)


def gain(cls: str, bought: date | None, sold: date, g: float) -> Realised:
    lt = bought is not None and is_long_term(cls, bought, sold)
    return Realised("F", cls, bought, sold, 1, 0.0 if g >= 0 else -g, max(g, 0.0), lt,
                    rate_pct(cls, lt, sold))  # fmt: skip


# ------------------------------------------------------------------ classification


@pytest.mark.parametrize(
    ("asset", "category", "want"),
    [
        ("equity", "Equity Scheme - ELSS", "equity"),
        ("hybrid", "Hybrid Scheme - Aggressive Hybrid Fund", "equity"),
        ("hybrid", "Hybrid Scheme - Arbitrage Fund", "equity"),
        ("hybrid", "Hybrid Scheme - Conservative Hybrid Fund", "other"),
        ("debt", "Debt Scheme - Liquid Fund", "debt"),
        ("gold", "Other Scheme - FoF Domestic", "other"),
    ],
)
def test_tax_class(asset: str, category: str, want: str) -> None:
    assert tax_class(asset, category) == want


def test_holding_periods() -> None:
    # equity: more than 12 months; exactly 12 months is still short term
    assert not is_long_term("equity", D(2024, 1, 10), D(2025, 1, 10))
    assert is_long_term("equity", D(2024, 1, 10), D(2025, 1, 11))
    # debt bought from Apr 2023: never long term
    assert not is_long_term("debt", D(2023, 4, 1), D(2030, 1, 1))
    # debt bought before: 24 months after Budget 2024, 36 before it
    assert is_long_term("debt", D(2022, 1, 1), D(2024, 8, 1))
    assert not is_long_term("debt", D(2022, 1, 1), D(2024, 7, 1))
    # gold FoF bought after Apr 2023: slab until Apr 2025, then 24 months
    assert not is_long_term("other", D(2023, 5, 1), D(2025, 3, 31))
    assert is_long_term("other", D(2023, 5, 1), D(2025, 6, 1))
    assert long_term_from("equity", D(2025, 6, 1), D(2025, 12, 1)) == D(2026, 6, 2)
    assert long_term_from("debt", D(2023, 5, 1), D(2026, 1, 1)) is None
    assert add_months(D(2024, 1, 31), 1) == D(2024, 2, 29)


def test_rates_and_years() -> None:
    assert rate_pct("equity", True, D(2024, 7, 23)) == 12.5
    assert rate_pct("equity", True, D(2024, 7, 22)) == 10.0
    assert rate_pct("equity", False, D(2025, 1, 1)) == 20.0
    assert rate_pct("equity", False, D(2024, 1, 1)) == 15.0
    assert rate_pct("debt", False, D(2025, 1, 1)) is None
    assert rate_pct("other", True, D(2025, 1, 1)) == 12.5
    assert fy_of(D(2026, 3, 31)) == "2025-26" and fy_of(D(2026, 4, 1)) == "2026-27"
    assert fy_bounds("2025-26") == (D(2025, 4, 1), D(2026, 3, 31))
    assert ltcg_exemption("2024-25") == 125_000 and ltcg_exemption("2023-24") == 100_000
    for bad in ("2025-27", "2025", "FY26"):
        with pytest.raises(ValueError, match="financial year"):
            fy_bounds(bad)


# ------------------------------------------------------------------ FIFO matching


def test_fifo_matches_oldest_lots_first() -> None:
    txns = [buy(D(2024, 1, 10), 100, 10), buy(D(2025, 6, 1), 100, 12),
            sell(D(2025, 8, 1), 150, 20)]  # fmt: skip
    matches, lots = fifo(txns)
    assert [(m.bought, m.units, round(m.gain)) for m in matches] == [
        (D(2024, 1, 10), 100, 1000),
        (D(2025, 6, 1), 50, 400),
    ]
    assert [(lot.bought, lot.units) for lot in lots] == [(D(2025, 6, 1), 50)]
    rows = classify("F", "equity", matches)
    assert [(r.long_term, r.rate_pct) for r in rows] == [(True, 12.5), (False, 20.0)]


def test_fifo_unmatched_sale_books_no_gain() -> None:
    matches, lots = fifo([sell(D(2025, 5, 1), 10, 50)])
    assert matches[0].bought is None and matches[0].gain == 0 and not lots
    assert not classify("F", "equity", matches)[0].long_term


# ------------------------------------------------------------------ yearly gains and set-off


def test_gains_exemption_and_tax() -> None:
    rows = [
        gain("equity", D(2024, 1, 1), D(2025, 8, 1), 200_000),  # LTCG 12.5%
        gain("equity", D(2025, 6, 1), D(2025, 8, 1), 10_000),  # STCG 20%
        gain("debt", D(2024, 1, 1), D(2025, 9, 1), 5_000),  # slab
        gain("equity", D(2024, 1, 1), D(2024, 8, 1), 99_999),  # other year
    ]
    g = compute_gains(rows, "2025-26", slab_rate_pct=30)
    assert (g.ltcg_equity, g.stcg_equity, g.stcg_slab) == (200_000, 10_000, 5_000)
    assert g.exemption_used == 125_000
    # 75k * 12.5% + 10k * 20% + 5k * 30%
    assert g.tax == pytest.approx(9_375 + 2_000 + 1_500)
    assert {(b.term, b.rate_pct): b.gain for b in g.taxable} == {
        ("long", 12.5): 75_000, ("short", 20.0): 10_000, ("short", None): 5_000,
    }  # fmt: skip


def test_loss_set_off_rules() -> None:
    # a long-term loss cannot reduce short-term gains
    rows = [gain("equity", D(2024, 1, 1), D(2025, 8, 1), -30_000),
            gain("equity", D(2025, 6, 1), D(2025, 8, 1), 20_000)]  # fmt: skip
    g = compute_gains(rows, "2025-26", 30)
    assert g.lt_losses == 30_000 and g.tax == pytest.approx(4_000)
    # a short-term loss reduces the highest-taxed gain first: STCG at 20% before LTCG at 12.5%
    rows = [
        gain("debt", D(2024, 1, 1), D(2025, 9, 1), -8_000),  # short-term (slab) loss
        gain("equity", D(2025, 6, 1), D(2025, 9, 1), 10_000),  # STCG 20%
        gain("other", D(2022, 1, 1), D(2025, 9, 1), 5_000),
    ]  # non-equity LTCG 12.5%
    g = compute_gains(rows, "2025-26", 10)
    assert g.st_losses == 8_000
    assert g.tax == pytest.approx(2_000 * 0.20 + 5_000 * 0.125)
    # long-term loss is used before the exemption, so less exemption is used
    rows = [gain("equity", D(2024, 1, 1), D(2025, 8, 1), 150_000),
            gain("equity", D(2024, 1, 1), D(2025, 9, 1), -50_000)]  # fmt: skip
    g = compute_gains(rows, "2025-26", 30)
    assert g.exemption_used == 100_000 and g.tax == 0


def test_gains_notes() -> None:
    rows = [gain("equity", D(2017, 6, 1), D(2025, 8, 1), 1_000), gain("equity", None,
            D(2025, 8, 1), 0)]  # fmt: skip
    notes = " ".join(compute_gains(rows, "2025-26", 30).notes)
    assert "grandfathered" in notes and "no purchase on record" in notes


def old_lot(cost: float, proceeds: float, units: float = 100) -> Realised:
    return Realised("INF1", "equity", D(2016, 5, 1), D(2025, 8, 1), units, cost, proceeds, True,
                    12.5)  # fmt: skip


@pytest.mark.parametrize(
    ("cost", "nav_2018", "proceeds", "expected"),
    [
        (10_000, 150, 20_000, 15_000),  # FMV between cost and sale: FMV
        (10_000, 250, 20_000, 20_000),  # FMV above sale: capped at the sale value, no gain
        (18_000, 150, 20_000, 18_000),  # actual cost higher: actual cost
        (10_000, 150, 8_000, 10_000),  # sold at a loss: actual cost, the loss stays
    ],
)
def test_grandfathered_cost(cost: float, nav_2018: float, proceeds: float, expected: float) -> None:
    r = grandfather(old_lot(cost, proceeds), nav_2018)
    assert r.cost == expected and r.actual_cost == cost and r.grandfathered
    assert r.fmv_2018 == 100 * nav_2018


def test_grandfather_only_applies_to_old_long_term_equity() -> None:
    assert not grandfather(old_lot(10_000, 20_000), None).grandfathered  # no NAV on record
    recent = gain("equity", D(2023, 5, 1), D(2025, 8, 1), 5_000)
    assert grandfather(recent, 150) is recent
    debt = Realised("D", "debt", D(2016, 5, 1), D(2025, 8, 1), 1, 1, 2, True, 12.5)
    assert grandfather(debt, 150) is debt
    notes = " ".join(compute_gains([grandfather(old_lot(10_000, 20_000), 150)], "2025-26",
                                   30).notes)  # fmt: skip
    assert "uses the grandfathered cost" in notes and "no 31 Jan 2018 NAV" not in notes


@pytest.mark.parametrize(
    ("day", "index"),
    [
        (D(2025, 4, 1), 0),
        (D(2025, 6, 15), 0),
        (D(2025, 6, 16), 1),
        (D(2025, 9, 15), 1),
        (D(2025, 12, 15), 2),
        (D(2025, 12, 16), 3),
        (D(2026, 1, 20), 3),
        (D(2026, 3, 15), 3),
        (D(2026, 3, 16), 4),
        (D(2026, 3, 31), 4),
    ],
)
def test_itr_period(day: date, index: int) -> None:
    assert period_index(day) == index


def test_quarterly_and_schedule_112a() -> None:
    rows = [
        gain("equity", D(2023, 1, 1), D(2025, 5, 1), 40_000),  # LTCG equity, period 0
        gain("equity", D(2023, 1, 1), D(2025, 5, 2), -5_000),  # netted in the same period
        gain("equity", D(2025, 1, 1), D(2025, 7, 1), 3_000),  # STCG equity, period 1
        gain("debt", D(2024, 1, 1), D(2026, 3, 20), 2_000),  # slab, period 4
        gain("other", D(2021, 1, 1), D(2026, 1, 5), 7_000),  # LTCG other, period 3
        gain("equity", D(2023, 1, 1), D(2024, 5, 1), 99_000),  # another year: left out
    ]
    p = quarterly(rows, "2025-26")
    assert [x.ltcg_equity for x in p] == [35_000, 0, 0, 0, 0]
    assert p[1].stcg_equity == 3_000 and p[4].stcg_slab == 2_000 and p[3].ltcg_other == 7_000
    assert sum(x.ltcg_equity for x in p) == compute_gains(rows, "2025-26", 30).ltcg_equity

    s = schedule_112a([*rows, grandfather(old_lot(10_000, 20_000), 150)], "2025-26")
    assert [r.isin for r in s] == ["F", "INF1"]
    f, old = s
    assert f.units == 2 and f.gain == 35_000 and f.fmv_2018 is None and not f.grandfathered
    assert old.actual_cost == 10_000 and old.cost == 15_000 and old.fmv_2018 == 15_000
    assert old.gain == 5_000 and old.grandfathered


# ------------------------------------------------------------------ harvesting


def _lots(cls: str = "equity") -> list[LotView]:
    from app.portfolio.tax import OpenLot

    lots = [OpenLot(D(2024, 1, 10), 100, 10), OpenLot(D(2024, 3, 10), 100, 10),
            OpenLot(D(2025, 9, 1), 100, 20)]  # fmt: skip
    return lot_views("Fund A", "A", cls, lots, nav=20, today=D(2026, 1, 15))


def test_lot_views() -> None:
    views = _lots()
    assert [(v.long_term, v.gain) for v in views] == [(True, 1000), (True, 1000), (False, 0)]
    assert views[2].long_term_from == D(2026, 9, 2)


def test_harvest_stops_at_room_and_short_term_lots() -> None:
    by_fund = group_by_fund(_lots())
    steps = harvest_plan(by_fund, room=1_500)
    assert len(steps) == 1
    assert steps[0].units == pytest.approx(150) and steps[0].gain == pytest.approx(1_500)
    # plenty of room: only the long-term lots, never the short-term one
    steps = harvest_plan(by_fund, room=10_000)
    assert steps[0].units == 200 and steps[0].gain == 2_000
    assert harvest_plan(by_fund, room=0) == []
    # debt funds have no exemption to harvest
    assert harvest_plan(group_by_fund(_lots("debt")), room=10_000) == []


def test_harvest_prefers_bigger_gains_and_skips_losing_funds() -> None:
    from app.portfolio.tax import OpenLot

    big = lot_views("Big", "B", "equity", [OpenLot(D(2024, 1, 1), 100, 10)], 50, D(2026, 1, 1))
    loss = lot_views("Loss", "L", "equity", [OpenLot(D(2024, 1, 1), 100, 30)], 20, D(2026, 1, 1))
    steps = harvest_plan(group_by_fund([*_lots(), *big, *loss]), room=5_000)
    assert [s.isin for s in steps] == ["B", "A"]
    assert steps[0].gain == 4_000 and steps[1].gain == pytest.approx(1_000)


def test_harvest_skips_elss_units_in_lock_in() -> None:
    from app.portfolio.tax import OpenLot, lock_in_months

    assert lock_in_months("Equity Scheme - ELSS") == 36
    assert lock_in_months(None, "Demo Tax Saver Fund") == 36
    assert lock_in_months("Equity Scheme - Flexi Cap Fund") == 0
    today = D(2026, 12, 10)
    lots = [OpenLot(D(2023, 11, 1), 100, 10),  # unlocked, long term
            OpenLot(D(2024, 6, 1), 100, 10),  # long term but locked until Jun 2027
            OpenLot(D(2024, 9, 1), 100, 10)]  # fmt: skip
    views = lot_views("ELSS", "X", "equity", lots, 20, today, lock_months=36)
    assert [v.locked(today) for v in views] == [False, True, True]
    assert views[1].locked_until == D(2027, 6, 1)
    steps = harvest_plan(group_by_fund(views), 10_000, today)
    assert steps[0].units == 100 and steps[0].gain == 1_000
    # FIFO: a locked oldest lot blocks the whole fund
    views = lot_views("ELSS", "X", "equity", lots[1:], 20, today, lock_months=36)
    assert harvest_plan(group_by_fund(views), 10_000, today) == []


def test_realised_equity_ltcg() -> None:
    rows = [gain("equity", D(2024, 1, 1), D(2025, 8, 1), 50_000),
            gain("equity", D(2024, 1, 1), D(2025, 9, 1), -60_000),
            gain("debt", D(2022, 1, 1), D(2025, 9, 1), 9_000)]  # fmt: skip
    assert realised_equity_ltcg(rows, "2025-26") == 0
    assert realised_equity_ltcg(rows[:1], "2025-26") == 50_000


def test_harvest_headline_is_written_in_code() -> None:
    from decimal import Decimal

    from app.schemas.portfolio import HarvestPlan, HarvestStepOut
    from app.tools.tax_tools import _headline, _inr

    assert _inr(Decimal(125000)) == "₹1,25,000" and _inr(Decimal(999)) == "₹999"
    assert _inr(Decimal(-1234567)) == "₹-12,34,567"
    base = {"fy": "2026-27", "as_of": D(2026, 12, 10), "ltcg_exemption": Decimal(125000),
            "unrealised": [], "notes": []}  # fmt: skip
    step = HarvestStepOut(isin="A", scheme_name="A", units=Decimal(1), amount=Decimal(1),
                          gain=Decimal(97709))  # fmt: skip
    plan = HarvestPlan(**base, realised_ltcg=Decimal(0), room=Decimal(125000), steps=[step] * 3,
                       total_gain=Decimal(97709), tax_avoided=Decimal(12214))  # fmt: skip
    text = _headline(plan)
    assert "₹97,709" in text and "3 funds" in text and "₹12,214" in text
    assert "₹27,291 of the ₹1,25,000 exemption left stays unused" in text
    used = HarvestPlan(**base, realised_ltcg=Decimal(130000), room=Decimal(0), steps=[],
                       total_gain=Decimal(0), tax_avoided=Decimal(0))  # fmt: skip
    assert "already used" in _headline(used)
    none = HarvestPlan(**base, realised_ltcg=Decimal(0), room=Decimal(125000), steps=[],
                       total_gain=Decimal(0), tax_avoided=Decimal(0))  # fmt: skip
    assert "no fund has long-term equity gains" in _headline(none)
