"""Bring each asset and liability from the value the user gave on `as_of` to a later day.

- bank accounts linked to an account: the balance given plus the account's transactions since;
- FD: quarterly compounding at the rate given; PPF, EPF and other rate-bearing assets: annual
  compounding, pro rata for part years (PPF and EPF credit interest yearly; this is an estimate);
- loans with a rate and an EMI: one month's interest added and one EMI taken per whole month;
- everything else (stocks, gold, property, NPS, credit cards): the value given, unchanged.

Mutual funds are not items: they come live from the portfolio (ADR-0017).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Literal

Side = Literal["asset", "liability"]

ASSET_KINDS: dict[str, tuple[str, str]] = {
    # kind: (label, asset class)
    "bank": ("Bank balance", "cash"),
    "fd": ("Fixed deposit", "debt"),
    "ppf": ("PPF", "debt"),
    "epf": ("EPF", "debt"),
    "nps": ("NPS", "hybrid"),
    "stocks": ("Stocks", "equity"),
    "gold": ("Gold", "gold"),
    "property": ("Property", "real_estate"),
    "other_asset": ("Other asset", "other"),
}
LIABILITY_KINDS: dict[str, str] = {
    "home_loan": "Home loan",
    "car_loan": "Car loan",
    "personal_loan": "Personal loan",
    "education_loan": "Education loan",
    "credit_card": "Credit card",
    "other_loan": "Other loan",
}
CLASS_LABELS = {
    "equity": "Equity",
    "debt": "Debt",
    "hybrid": "Hybrid",
    "gold": "Gold",
    "cash": "Cash",
    "real_estate": "Real estate",
    "other": "Other",
}
ACCRUING = {"fd", "ppf", "epf"}


@dataclass(frozen=True)
class Item:
    side: Side
    kind: str
    amount: float
    as_of: date
    rate_pct: float | None = None
    emi: float | None = None


@dataclass(frozen=True)
class Valued:
    value: float
    method: str


def whole_months(start: date, end: date) -> int:
    """Whole calendar months from start to end. A month counts once its day comes round, or its
    last day when the month is shorter (an EMI on the 31st falls on 28 February)."""
    if end <= start:
        return 0
    months = (end.year - start.year) * 12 + end.month - start.month
    due = min(start.day, calendar.monthrange(end.year, end.month)[1])
    return months - (1 if end.day < due else 0)


def accrue(kind: str, amount: float, rate_pct: float, start: date, end: date) -> float:
    days = max((end - start).days, 0)
    r = rate_pct / 100
    if kind == "fd":
        return float(amount * (1 + r / 4) ** (4 * days / 365))
    return float(amount * (1 + r) ** (days / 365))


def amortise(balance: float, rate_pct: float, emi: float, months: int) -> float:
    """Outstanding after `months` EMIs; never below zero."""
    r = rate_pct / 1200
    for _ in range(months):
        if balance <= 0:
            return 0.0
        balance = balance * (1 + r) - emi
    return max(balance, 0.0)


def months_to_close(balance: float, rate_pct: float, emi: float) -> int | None:
    """EMIs left to pay off the loan; None if the EMI doesn't cover the interest."""
    r = rate_pct / 1200
    if balance <= 0:
        return 0
    if emi <= balance * r:
        return None
    n = 0
    while balance > 0 and n < 1200:
        balance = balance * (1 + r) - emi
        n += 1
    return n


def value_on(item: Item, on: date, bank_flow: float = 0.0) -> Valued:
    """The item's value on `on`. `bank_flow` is the linked account's net flow after as_of."""
    if on < item.as_of:
        return Valued(item.amount, "as entered")
    if item.side == "asset":
        if item.kind == "bank":
            return Valued(item.amount + bank_flow, "balance plus transactions since")
        if item.kind in ACCRUING and item.rate_pct:
            return Valued(
                accrue(item.kind, item.amount, item.rate_pct, item.as_of, on),
                f"interest at {item.rate_pct:g}% since {item.as_of.isoformat()}",
            )
        return Valued(item.amount, "as entered")
    if item.rate_pct is not None and item.emi:
        months = whole_months(item.as_of, on)
        return Valued(
            amortise(item.amount, item.rate_pct, item.emi, months),
            f"{months} EMI(s) paid since {item.as_of.isoformat()}",
        )
    return Valued(item.amount, "as entered")
