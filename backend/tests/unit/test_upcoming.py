"""Upcoming payments (ADR-0024): dates, the not-imported gap and the headline."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.schedule.upcoming import (
    Series,
    add_months,
    next_on_day,
    occurrences,
    schedule,
    tax_dates,
)
from app.schemas.upcoming import DueOut, KindTotal, UpcomingOut
from app.tools.upcoming_tools import headline


def test_month_arithmetic_clamps_to_month_end() -> None:
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert add_months(date(2026, 2, 28), 1, 31) == date(2026, 3, 31)
    assert next_on_day(7, date(2026, 12, 6)) == date(2026, 12, 7)
    assert next_on_day(7, date(2026, 12, 7)) == date(2027, 1, 7)  # strictly after
    assert next_on_day(31, date(2027, 2, 1)) == date(2027, 2, 28)


def test_monthly_series_keep_their_day_and_loans_stop() -> None:
    rent = Series("bill", "Rent", 28_000, "monthly", date(2027, 1, 31), "bank")
    assert occurrences(rent, date(2027, 1, 1), date(2027, 4, 30)) == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),  # back to the 31st, not stuck on the 28th
        date(2027, 4, 30),
    ]
    loan = Series("emi", "Car loan", 11_500, "monthly", date(2027, 1, 5), "net worth", remaining=2)
    assert occurrences(loan, date(2027, 1, 1), date(2027, 12, 31)) == [
        date(2027, 1, 5),
        date(2027, 2, 5),
    ]
    weekly = Series("bill", "Milk", 300, "weekly", date(2027, 1, 1), "bank")
    assert len(occurrences(weekly, date(2027, 1, 1), date(2027, 1, 31))) == 5
    with pytest.raises(ValueError, match="cadence"):
        occurrences(Series("bill", "X", 1, "daily", date(2027, 1, 1), "bank"), date(2027, 1, 1),
                    date(2027, 1, 2))  # fmt: skip


def test_dates_after_the_last_import_are_not_called_missed() -> None:
    today, end = date(2026, 12, 10), date(2027, 1, 9)
    netflix = Series("subscription", "Netflix", 799, "monthly", date(2026, 12, 5), "bank")
    emi = Series("emi", "Loan", 9_000, "monthly", date(2026, 12, 5), "net worth", from_data=False)
    dues = schedule([netflix, emi], today, end, data_through=date(2026, 11, 28))
    assert [(d.on, d.name, d.status) for d in dues] == [
        (date(2026, 12, 5), "Netflix", "not_imported"),
        (date(2027, 1, 5), "Loan", "upcoming"),  # not from bank data: never "not imported"
        (date(2027, 1, 5), "Netflix", "upcoming"),
    ]
    fresh = schedule([netflix], today, end, data_through=today)
    assert [d.status for d in fresh] == ["upcoming"]


def test_tax_dates_name_the_right_financial_year() -> None:
    found = tax_dates(date(2027, 3, 1), date(2027, 7, 31))
    assert [(d, n) for d, n, _ in found] == [
        (date(2027, 3, 15), "Advance tax, last instalment"),
        (date(2027, 3, 31), "Last day for 80C/80D"),
        (date(2027, 6, 15), "Advance tax, 1st instalment"),
        (date(2027, 7, 31), "Income tax return due"),
    ]
    assert "FY 2026-27" in found[1][2] and "FY 2026-27" in found[3][2]


def _due(day: int, name: str, amount: int | None, kind: str = "bill", status: str = "upcoming"
         ) -> DueOut:  # fmt: skip
    return DueOut.model_validate({
        "date": date(2026, 12, day), "kind": kind, "name": name,
        "amount": None if amount is None else Decimal(amount), "source": "bank", "status": status,
    })  # fmt: skip


def test_headline_quotes_totals_dates_and_the_import_gap() -> None:
    u = UpcomingOut(
        as_of=date(2026, 12, 10),
        days=30,
        data_through=date(2026, 11, 28),
        items=[
            _due(5, "Netflix", 799, "subscription", "not_imported"),
            _due(12, "Spotify", 119, "subscription"),
            _due(15, "Advance tax, 3rd instalment", None, "tax"),
            _due(26, "Card bill", 20_345),
        ],
        due_7d=Decimal(119),
        due_window=Decimal(20_464),
        not_imported_total=Decimal(799),
        by_kind=[
            KindTotal(kind="bill", label="Bills and rent", total=Decimal(20_345), count=1),
            KindTotal(kind="subscription", label="Subscriptions", total=Decimal(119), count=1),
        ],
        weeks=[],
        bank_balance=Decimal(10_000),
        after_window=Decimal(-10_464),
        low_balance=False,
        notes=[],
    )
    assert headline(u) == (
        "₹20,464 is due in the next 30 days across 2 payments, ₹119 of it in the next 7 days. "
        "By type: Bills and rent ₹20,345, Subscriptions ₹119. "
        "Next: Spotify ₹119 on 12 Dec; Card bill ₹20,345 on 26 Dec. "
        "Bank balance ₹10,000, ₹10,464 short of these payments (income not counted). "
        "₹799 more was expected since the last import (28 Nov) and may already be paid. "
        "Tax dates, with no amount (it depends on your tax): Advance tax, 3rd instalment on 15 Dec."
    )
    week = u.model_copy(update={"days": 7})
    assert headline(week).startswith(
        "₹20,464 is due in the next 7 days across 2 payments. By type:"
    )
    empty = u.model_copy(update={"items": [_due(5, "Netflix", 799, status="not_imported")]})
    assert headline(empty) == "Nothing recurring is due in the next 30 days."
