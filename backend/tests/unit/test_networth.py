"""Net worth valuation (ADR-0020)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.networth.valuation import (
    Item,
    accrue,
    amortise,
    months_to_close,
    value_on,
    whole_months,
)
from app.schemas.networth import NetWorthItemIn
from app.services.networth import month_back


@pytest.mark.parametrize(
    ("start", "end", "want"),
    [
        (date(2026, 1, 15), date(2026, 1, 14), 0),
        (date(2026, 1, 15), date(2026, 2, 14), 0),
        (date(2026, 1, 15), date(2026, 2, 15), 1),
        (date(2026, 1, 31), date(2026, 2, 28), 1),  # short month: due on its last day
        (date(2025, 11, 30), date(2026, 2, 28), 3),
        (date(2025, 11, 30), date(2026, 3, 29), 3),
        (date(2025, 12, 10), date(2026, 12, 10), 12),
    ],
)
def test_whole_months(start: date, end: date, want: int) -> None:
    assert whole_months(start, end) == want


def test_accrue_and_amortise() -> None:
    year = (date(2026, 1, 1), date(2027, 1, 1))
    assert accrue("fd", 100_000, 7, *year) == pytest.approx(100_000 * 1.0175**4)
    assert accrue("ppf", 100_000, 7.1, *year) == pytest.approx(107_100)
    assert accrue("ppf", 100_000, 7.1, date(2026, 1, 1), date(2026, 1, 1)) == 100_000
    # 40 lakh at 9%: 30,000 interest a month, so a 38,000 EMI clears about 8,000 of principal
    assert 40_00_000 - amortise(40_00_000, 9, 38_000, 1) == pytest.approx(8_000)
    assert amortise(50_000, 12, 20_000, 10) == 0
    assert months_to_close(40_00_000, 9, 38_000) == 209
    assert months_to_close(1_00_000, 12, 1_000) is None  # EMI only covers the interest
    assert months_to_close(0, 9, 1_000) == 0


def test_value_on() -> None:
    as_of = date(2026, 1, 10)
    bank = Item("asset", "bank", 50_000, as_of)
    assert value_on(bank, date(2026, 12, 10), bank_flow=12_500).value == 62_500
    fd = Item("asset", "fd", 1_00_000, as_of, rate_pct=7)
    assert value_on(fd, date(2027, 1, 10)).value == pytest.approx(1_07_186, abs=1)
    gold = Item("asset", "gold", 2_00_000, as_of, rate_pct=None)
    assert value_on(gold, date(2026, 12, 10)).method == "as entered"
    loan = Item("liability", "car_loan", 4_00_000, as_of, rate_pct=9.5, emi=11_500)
    v = value_on(loan, date(2026, 4, 10))
    assert v.value == pytest.approx(amortise(4_00_000, 9.5, 11_500, 3))
    assert v.method == "3 EMI(s) paid since 2026-01-10"
    card = Item("liability", "credit_card", 30_000, as_of)
    assert value_on(card, date(2026, 12, 10)).value == 30_000
    assert value_on(fd, date(2026, 1, 1)).value == 1_00_000  # before as_of: as entered


def test_month_back() -> None:
    assert month_back("2026-12", 12) == "2025-12"
    assert month_back("2026-01", 1) == "2025-12"
    assert month_back("2026-03", 0) == "2026-03"


def test_item_input_rules() -> None:
    ok = NetWorthItemIn(
        side="liability", kind="home_loan", name="Home", amount=Decimal(1), emi=Decimal(5)
    )
    assert ok.emi == 5
    for bad, msg in [
        ({"side": "asset", "kind": "home_loan"}, "kind must be one of"),
        ({"side": "liability", "kind": "fd"}, "kind must be one of"),
        ({"side": "asset", "kind": "fd", "emi": 100}, "emi applies to liabilities"),
        ({"side": "asset", "kind": "fd", "account_id": "6f1c1e1e-5b9f-4a52-9a43-9a1d1c1e1e1e"},
         "only a bank balance"),
    ]:  # fmt: skip
        with pytest.raises(ValueError, match=msg):
            NetWorthItemIn(name="x", amount=Decimal(1), **bad)  # type: ignore[arg-type]
