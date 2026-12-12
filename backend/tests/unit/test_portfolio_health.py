"""Portfolio health maths, labels and the fund data loader (ADR-0021)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.portfolio.health import (
    Fund,
    direct_saving,
    direct_twin_name,
    exposures,
    overlap,
    overlaps,
    projected_difference,
    same_category,
    sector_split,
    subcategory,
    weighted_ter,
)
from app.scripts.load_fund_data import read_holdings, read_ratios
from app.services.portfolio_health import short


def fund(isin: str, value: float, holdings: dict[str, float], **kw: object) -> Fund:
    return Fund(
        isin=isin,
        name=str(kw.get("name", isin)),
        category=kw.get("category", "Equity Scheme - Flexi Cap Fund"),  # type: ignore[arg-type]
        asset_class=str(kw.get("asset_class", "equity")),
        plan=kw.get("plan"),  # type: ignore[arg-type]
        value=value,
        expense_ratio_pct=kw.get("ter"),  # type: ignore[arg-type]
        holdings={
            h: ("Financials" if h.startswith("Bank") else "IT", w) for h, w in holdings.items()
        },
    )


A = fund("A", 100_000, {"Bank1": 10, "Soft1": 8, "Bank2": 5})
B = fund("B", 50_000, {"Bank1": 6, "Soft1": 12, "Auto1": 4}, category="Equity Scheme - ELSS")
C = fund("C", 50_000, {"Gilt": 40}, asset_class="debt", category="Debt Scheme - Gilt Fund")


def test_overlap_is_sum_of_smaller_weights() -> None:
    o = overlap(A, B)
    assert (o.pct, o.common) == (14.0, 2)  # min(10,6) + min(8,12)
    assert overlap(A, C).common == 0
    assert [(x.a, x.b) for x in overlaps([A, B, C])] == [("A", "B")]  # no-overlap pairs dropped


def test_exposure_looks_through_equity_funds_only() -> None:
    rows = {e.holding: e for e in exposures([A, B, C])}
    assert "Gilt" not in rows
    assert rows["Bank1"].value == pytest.approx(100_000 * 0.10 + 50_000 * 0.06)
    assert rows["Bank1"].pct == pytest.approx(13_000 / 150_000 * 100, abs=0.01)
    assert rows["Bank1"].funds == 2 and rows["Auto1"].funds == 1
    assert dict(sector_split([A, B, C]))["Financials"] == pytest.approx(13_000 + 5_000)


def test_direct_saving_and_projection() -> None:
    regular = fund("R", 200_000, {}, plan="regular", ter=1.65)
    direct = fund("D", 200_000, {}, plan="direct", ter=0.60)
    ds = direct_saving(regular, direct)
    assert ds is not None
    assert ds.cost_per_year == pytest.approx(2_100)
    assert ds.horizon_difference == pytest.approx(200_000 * (1.114**10 - 1.1035**10), rel=1e-9)
    assert direct_saving(regular, fund("D", 1, {}, ter=None)) is None
    assert direct_saving(direct, regular) is None  # "direct" dearer: nothing saved
    assert projected_difference(100, 12, 1, 1, 10) == 0


def test_twins_labels_and_categories() -> None:
    assert direct_twin_name("Demo Mid Cap Fund - Regular Growth (synthetic)") == (
        "Demo Mid Cap Fund - Direct Growth (synthetic)"
    )
    assert direct_twin_name("Demo Mid Cap Fund - Direct Growth") is None
    assert (
        short("Demo Mid Cap Fund - Regular Growth (synthetic)")
        == "Demo Mid Cap Fund (regular plan)"
    )
    assert short("Axis Bluechip Fund - Direct Plan - Growth") == "Axis Bluechip Fund"
    assert short("Plain Index Fund") == "Plain Index Fund"
    assert subcategory("Equity Scheme - Flexi Cap Fund") == "Flexi Cap Fund"
    assert subcategory(None) is None
    twin = fund("A2", 10, {}, category="Equity Scheme - Flexi Cap Fund")
    assert list(same_category([A, B, C, twin])) == ["Flexi Cap Fund"]


def test_weighted_ter() -> None:
    funds = [fund("X", 300, {}, ter=1.0), fund("Y", 100, {}, ter=0.2), fund("Z", 100, {}, ter=None)]
    ter, coverage = weighted_ter(funds)
    assert ter == pytest.approx(0.8) and coverage == pytest.approx(80.0)
    assert weighted_ter([fund("Z", 1, {})]) == (None, 0.0)


def test_loader_parses_and_skips_bad_rows(tmp_path: Path) -> None:
    ter = tmp_path / "ter.csv"
    ter.write_text("isin,expense_ratio_pct\ninf0x1,0.45\nINF0X2,abc\nINF0X3,9\n", encoding="utf-8")
    assert read_ratios(ter) == {"INF0X1": Decimal("0.45")}
    holdings = tmp_path / "h.csv"
    holdings.write_text(
        "isin,holding,sector,weight_pct,as_of\n"
        "INF0X1,Bank One,Financials,9.5,2026-10-31\n"
        "INF0X1,Soft Two,,4,2026-11-30\n"
        "INF0X1,,IT,3,2026-11-30\n"
        "INF0X1,Bad Weight,IT,0,2026-11-30\n"
        "INF0X2,Gilt,Bonds,x,2026-11-30\n",
        encoding="utf-8",
    )
    parsed = read_holdings(holdings)
    assert list(parsed) == ["INF0X1"]
    as_of, rows = parsed["INF0X1"]
    assert as_of == date(2026, 11, 30)
    assert rows == [("Bank One", "Financials", Decimal("9.5")), ("Soft Two", None, Decimal("4"))]


def test_answers_drop_an_echoed_headline_label() -> None:
    from app.agents.nodes import tidy_answer

    assert tidy_answer("Headline: Health check of 5 funds") == "Health check of 5 funds"
    assert tidy_answer("**Headline:** Net worth: ₹10") == "Net worth: ₹10"
    assert tidy_answer("The headline: stays as it is") == "The headline: stays as it is"
