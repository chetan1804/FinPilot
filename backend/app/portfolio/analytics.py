"""Holdings, returns and SIP detection over a user's mutual fund transactions.

Conventions:
- ``units`` are signed (+ bought, - sold); ``amount`` is the money that moved, always >= 0.
- Cost basis is FIFO by lot, the method Indian capital-gains rules use for mutual funds: a
  redemption consumes the oldest units first, and its gain is proceeds minus their cost.
- XIRR treats money paid in as negative and money received (redemptions, payouts and the
  current value at the valuation date) as positive. It is an annualised rate, so a holding younger
  than a year reports it but it is noisy; ``xirr`` is None when it cannot be solved.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

INFLOW_TYPES = frozenset({"purchase", "sip", "switch_in", "dividend_reinvest"})
OUTFLOW_TYPES = frozenset({"redemption", "switch_out"})
EPS_UNITS = 1e-3


@dataclass(frozen=True)
class Txn:
    txn_date: date
    txn_type: str
    amount: float
    units: float
    nav: float


# ------------------------------------------------------------------ XIRR


def _npv(rate: float, flows: Sequence[tuple[float, float]]) -> float:
    return float(sum(cf / (1.0 + rate) ** t for t, cf in flows))


def _dnpv(rate: float, flows: Sequence[tuple[float, float]]) -> float:
    return float(sum(-t * cf / (1.0 + rate) ** (t + 1) for t, cf in flows))


def xirr(cashflows: Iterable[tuple[date, float]]) -> float | None:
    """Annualised internal rate of return of dated cash flows, as a fraction (0.12 = 12%).

    Newton's method from 10%, falling back to bisection on [-99.99%, 10000%]. None when the flows
    do not change sign or no root is found.
    """
    items = sorted((d, cf) for d, cf in cashflows if cf)
    if not items or min(cf for _, cf in items) >= 0 or max(cf for _, cf in items) <= 0:
        return None
    t0 = items[0][0]
    flows = [((d - t0).days / 365.0, cf) for d, cf in items]

    rate = 0.1
    for _ in range(50):
        f = _npv(rate, flows)
        df = _dnpv(rate, flows)
        if df == 0 or not math.isfinite(f) or not math.isfinite(df):
            break
        step = f / df
        nxt = rate - step
        if nxt <= -0.9999 or not math.isfinite(nxt):
            break
        if abs(step) < 1e-9:
            return nxt
        rate = nxt

    lo, hi = -0.9999, 100.0
    f_lo, f_hi = _npv(lo, flows), _npv(hi, flows)
    if not (math.isfinite(f_lo) and math.isfinite(f_hi)) or f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = _npv(mid, flows)
        if abs(f_mid) < 1e-7 or hi - lo < 1e-10:
            return mid
        if f_lo * f_mid < 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


# ------------------------------------------------------------------ holdings (FIFO)


@dataclass
class Lot:
    bought_on: date
    units: float
    cost_per_unit: float


@dataclass
class Position:
    """The state of one scheme after replaying its transactions."""

    units: float = 0.0
    cost: float = 0.0  # cost of the units still held (FIFO)
    invested_total: float = 0.0  # all money ever paid in
    withdrawn_total: float = 0.0  # all money ever received (redemptions + payouts)
    realised_gain: float = 0.0
    first_date: date | None = None
    lots: list[Lot] = field(default_factory=list)
    unmatched_units: float = 0.0  # units sold that no earlier purchase covers (partial statement)

    def avg_holding_days(self, as_of: date) -> int:
        held = [lot for lot in self.lots if lot.units > EPS_UNITS]
        total = sum(lot.units for lot in held)
        if total <= 0:
            return 0
        return round(sum((as_of - lot.bought_on).days * lot.units for lot in held) / total)

    def units_held_longer_than(self, as_of: date, days: int) -> float:
        return sum(
            lot.units for lot in self.lots if lot.units > 0 and (as_of - lot.bought_on).days > days
        )


def replay(txns: Iterable[Txn]) -> Position:
    """Replay a scheme's transactions in date order (inflows before outflows on the same day)."""
    pos = Position()
    queue: deque[Lot] = deque()
    ordered = sorted(txns, key=lambda t: (t.txn_date, t.txn_type in OUTFLOW_TYPES))
    for t in ordered:
        if pos.first_date is None:
            pos.first_date = t.txn_date
        if t.txn_type in INFLOW_TYPES and t.units > 0:
            queue.append(Lot(t.txn_date, t.units, t.amount / t.units if t.units else t.nav))
            pos.units += t.units
            pos.cost += t.amount
            pos.invested_total += t.amount
        elif t.txn_type in OUTFLOW_TYPES:
            to_sell = abs(t.units)
            cost_out = 0.0
            while to_sell > EPS_UNITS and queue:
                lot = queue[0]
                take = min(lot.units, to_sell)
                cost_out += take * lot.cost_per_unit
                lot.units -= take
                to_sell -= take
                if lot.units <= EPS_UNITS:
                    queue.popleft()
            if to_sell > EPS_UNITS:
                # sold units we never saw bought: the statement starts mid-way. Treat their cost
                # as the sale price (no gain) rather than inventing one.
                pos.unmatched_units += to_sell
                cost_out += to_sell * t.nav
            pos.units = max(0.0, pos.units - abs(t.units))
            pos.cost = max(0.0, pos.cost - cost_out)
            pos.withdrawn_total += t.amount
            pos.realised_gain += t.amount - cost_out
        elif t.txn_type == "dividend_payout":
            pos.withdrawn_total += t.amount
            pos.realised_gain += t.amount
    pos.lots = list(queue)
    if pos.units < EPS_UNITS:
        pos.units = 0.0
        pos.cost = 0.0
    return pos


def scheme_cashflows(txns: Iterable[Txn], value: float, as_of: date) -> list[tuple[date, float]]:
    """Cash flows for XIRR: paid in negative, received positive, current value at ``as_of``."""
    flows: list[tuple[date, float]] = []
    for t in txns:
        if t.txn_type in {"purchase", "sip", "switch_in"}:
            flows.append((t.txn_date, -t.amount))
        elif t.txn_type in OUTFLOW_TYPES or t.txn_type == "dividend_payout":
            flows.append((t.txn_date, t.amount))
        # dividend_reinvest moves no money: it is units bought with the payout
    if value > 0:
        flows.append((as_of, value))
    return flows


# ------------------------------------------------------------------ SIP detection


@dataclass(frozen=True)
class Sip:
    amount: float
    day_of_month: int
    start: date
    last: date
    instalments: int
    active: bool


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def detect_sip(txns: Sequence[Txn], as_of: date) -> Sip | None:
    """A monthly SIP in one scheme: purchases marked ``sip``, or at least three monthly purchases
    of about the same amount. Uses the most recent run of such instalments."""
    buys = sorted(
        (t for t in txns if t.txn_type in {"sip", "purchase"} and t.amount > 0),
        key=lambda t: t.txn_date,
    )
    if not buys:
        return None
    marked = [t for t in buys if t.txn_type == "sip"]
    run: list[Txn] = []
    if len(marked) >= 2:
        run = marked
    else:
        # walk back from the latest purchase while instalments stay monthly and similar
        run = [buys[-1]]
        for t in reversed(buys[:-1]):
            prev = run[-1]
            gap = _months_between(t.txn_date, prev.txn_date)
            similar = abs(t.amount - prev.amount) <= 0.05 * max(prev.amount, 1.0)
            if gap >= 2:
                break
            if gap == 1 and similar:
                run.append(t)
            # otherwise a top-up of a different size: skip it and keep walking back
        run.reverse()
        if len(run) < 3:
            return None
    last = run[-1]
    amounts = sorted(t.amount for t in run[-6:])
    amount = amounts[len(amounts) // 2]  # median of the recent instalments
    days = sorted(t.txn_date.day for t in run[-6:])
    return Sip(
        amount=amount,
        day_of_month=days[len(days) // 2],
        start=run[0].txn_date,
        last=last.txn_date,
        instalments=len(run),
        active=(as_of - last.txn_date).days <= 40,
    )


# ------------------------------------------------------------------ value over time


def month_ends(start: date, end: date) -> list[date]:
    """Last day of each month from ``start``'s month to ``end`` (``end`` itself last)."""
    out: list[date] = []
    y, m = start.year, start.month
    while True:
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        last = date.fromordinal(date(ny, nm, 1).toordinal() - 1)
        if last >= end:
            out.append(end)
            return out
        out.append(last)
        y, m = ny, nm


def nav_on(history: Sequence[tuple[date, float]], day: date) -> float | None:
    """The latest NAV on or before ``day`` (history sorted by date)."""
    lo, hi = 0, len(history)
    while lo < hi:
        mid = (lo + hi) // 2
        if history[mid][0] <= day:
            lo = mid + 1
        else:
            hi = mid
    return history[lo - 1][1] if lo else None


def units_on(txns: Sequence[Txn], day: date) -> float:
    total = 0.0
    for t in txns:
        if t.txn_date > day:
            continue
        if t.txn_type in INFLOW_TYPES:
            total += abs(t.units)
        elif t.txn_type in OUTFLOW_TYPES:
            total -= abs(t.units)
    return max(0.0, total)


def net_invested_on(txns: Sequence[Txn], day: date) -> float:
    """Money paid in minus money taken out, up to ``day``."""
    total = 0.0
    for t in txns:
        if t.txn_date > day:
            continue
        if t.txn_type in {"purchase", "sip", "switch_in"}:
            total += t.amount
        elif t.txn_type in OUTFLOW_TYPES or t.txn_type == "dividend_payout":
            total -= t.amount
    return total


# ------------------------------------------------------------------ classification

_CLASS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("gold", re.compile(r"\bgold\b|silver", re.I)),
    ("hybrid", re.compile(r"hybrid|balanced|asset allocation|multi asset|arbitrage|"
                          r"equity savings", re.I)),
    ("equity", re.compile(r"equity|elss|index|etf|large|mid|small|flexi|multi cap|focused|value|"
                          r"contra|dividend yield|sectoral|thematic", re.I)),
    ("debt", re.compile(r"debt|liquid|overnight|money market|gilt|bond|duration|credit risk|"
                        r"banking and psu|floater|corporate|income", re.I)),
]  # fmt: skip


def asset_class(category: str | None, name: str = "") -> str:
    """equity | debt | hybrid | gold | other, from the AMFI category (or the scheme name)."""
    prefix = (category or "").lower()
    for cls in ("equity", "debt", "hybrid"):
        if prefix.startswith(f"{cls} scheme"):
            return cls
    for text in (category or "", name):
        for cls, pattern in _CLASS_PATTERNS:
            if text and pattern.search(text):
                return cls
    return "other"


def plan_of(name: str) -> str | None:
    lowered = name.lower()
    if "direct" in lowered:
        return "direct"
    if "regular" in lowered:
        return "regular"
    return None
