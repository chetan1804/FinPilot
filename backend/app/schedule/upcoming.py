"""Upcoming payments (ADR-0024): the next dates of recurring money going out.

A ``Series`` is anything that repeats (a SIP, a bill, a subscription, a loan EMI) with its
next date and cadence. ``occurrences`` lists its dates in a window, keeping the day of the
month for monthly and longer cadences (and clamping it in short months). Pure: no I/O.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Kind = Literal["sip", "emi", "bill", "subscription", "insurance", "tax"]
MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}
DAYS = {"weekly": 7, "biweekly": 14}


def add_months(d: date, months: int, day: int | None = None) -> date:
    """``d`` moved by ``months``, on ``day`` (default: ``d``'s day), clamped to month end."""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(day or d.day, calendar.monthrange(year, month)[1]))


def next_on_day(day: int, after: date) -> date:
    """The first date strictly after ``after`` that falls on ``day`` of its month (clamped)."""
    this = add_months(after, 0, day)
    return this if this > after else add_months(after, 1, day)


@dataclass(frozen=True)
class Series:
    kind: Kind
    name: str
    amount: float | None
    cadence: str  # weekly, biweekly, monthly, quarterly, half_yearly, yearly
    next_date: date
    source: str  # where it was found: bank, portfolio, net worth, tax calendar, ...
    remaining: int | None = None  # payments left (a loan), None if open-ended
    from_data: bool = True  # seen in imported transactions, so a date can be "not imported"


def occurrences(s: Series, start: date, end: date) -> list[date]:
    """Dates of ``s`` within ``[start, end]``."""
    out: list[date] = []
    k = 0
    while s.remaining is None or k < s.remaining:
        if s.cadence in MONTHS:
            d = add_months(s.next_date, MONTHS[s.cadence] * k, s.next_date.day)
        elif s.cadence in DAYS:
            d = s.next_date + timedelta(days=DAYS[s.cadence] * k)
        else:
            raise ValueError(f"unknown cadence: {s.cadence}")
        if d > end:
            break
        if d >= start:
            out.append(d)
        k += 1
    return out


#: (month, day, name, what): ``{fy}`` is the financial year the date belongs to.
TAX_DATES: tuple[tuple[int, int, str, str], ...] = (
    (6, 15, "Advance tax, 1st instalment", "15% of the year's tax not covered by TDS"),
    (9, 15, "Advance tax, 2nd instalment", "45% of the year's tax not covered by TDS"),
    (12, 15, "Advance tax, 3rd instalment", "75% of the year's tax not covered by TDS"),
    (3, 15, "Advance tax, last instalment", "all of the year's tax not covered by TDS"),
    (3, 31, "Last day for 80C/80D", "tax-saving investments for FY {fy}"),
    (7, 31, "Income tax return due", "for FY {fy}, without an audit"),
)


def tax_dates(start: date, end: date) -> list[tuple[date, str, str]]:
    """Income tax dates in the window: (date, name, what it is)."""
    found: list[tuple[date, str, str]] = []
    for year in range(start.year - 1, end.year + 2):
        for month, day, name, what in TAX_DATES:
            d = date(year, month, day)
            # 80C and ITR dates name the FY that ended (on 31 March); others the current FY
            fy_end = year if month <= 3 or name.startswith("Income tax return") else year + 1
            if start <= d <= end:
                found.append((d, name, what.format(fy=f"{fy_end - 1}-{fy_end % 100:02d}")))
    return sorted(found)


@dataclass(frozen=True)
class Due:
    on: date
    kind: Kind
    name: str
    amount: float | None
    source: str
    status: Literal["upcoming", "not_imported"]


def schedule(series: list[Series], today: date, end: date, data_through: date | None) -> list[Due]:
    """Every payment from ``series`` up to ``end``. Dates after the last imported transaction
    but before today are "not_imported": possibly paid, just not in NetFinMantra yet."""
    gap_start = data_through + timedelta(days=1) if data_through and data_through < today else today
    dues: list[Due] = []
    for s in series:
        start = gap_start if s.from_data else today
        for d in occurrences(s, start, end):
            status: Literal["upcoming", "not_imported"] = (
                "upcoming" if d >= today else "not_imported"
            )
            dues.append(Due(d, s.kind, s.name, s.amount, s.source, status))
    return sorted(dues, key=lambda x: (x.on, -(x.amount or 0), x.name))
