"""Capital gains on mutual funds and tax-loss/gain harvesting (ADR-0018). Pure functions, no I/O.

Indian rules modelled (resident individual):

- **Equity-oriented funds** (equity, index, ELSS, and hybrids that are taxed as equity:
  aggressive hybrid, arbitrage, equity savings, balanced advantage):
  long term if held more than 12 months. Sales on or after 23 Jul 2024: STCG 20%, LTCG 12.5%
  above ₹1.25 lakh a financial year. Earlier sales: 15% and 10% above ₹1 lakh (FY 2024-25 as a
  whole gets the ₹1.25 lakh exemption).
- **Debt funds bought on or after 1 Apr 2023** ("specified mutual funds"): always short term,
  taxed at the slab rate.
- **Other non-equity funds** (debt bought before 1 Apr 2023, gold and other funds of funds,
  non-equity hybrids): long term if held more than 24 months for sales on or after 23 Jul 2024
  (36 months before), LTCG 12.5% (20% with indexation before; indexation is not modelled);
  short term at the slab rate. Units of these bought from 1 Apr 2023 and sold before
  1 Apr 2025 were "specified" funds too, so always short term.
- **Set-off**: short-term losses offset short- or long-term gains; long-term losses offset only
  long-term gains. Losses are applied to the highest-taxed gains first.

- **Grandfathering** (section 112A): equity bought before 1 Feb 2018 has a cost of the higher of
  its actual cost and the lower of its value on 31 Jan 2018 and the sale value
  (``grandfather``); callers supply that value from the NAV history when they have it.

Not modelled: surcharge and cess, indexation, exit loads, STT, carry-forward of losses from
earlier years. Callers surface these as notes.

``schedule_112a`` and ``quarterly`` lay a year's sales out the way the ITR asks for them
(ADR-0026).
"""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date

from app.portfolio.analytics import EPS_UNITS, INFLOW_TYPES, OUTFLOW_TYPES, Txn

BUDGET_2024 = date(2024, 7, 23)  # Finance (No. 2) Act 2024 rates apply to sales from this day
SPECIFIED_MF_FROM = date(2023, 4, 1)  # debt funds bought from here are always short term
FOF_RELIEF_FROM = date(2025, 4, 1)  # non-debt FoFs sold from here can be long term again
GRANDFATHER_BEFORE = date(2018, 2, 1)
GRANDFATHER_FMV_DAY = date(2018, 1, 31)

ELSS_LOCK_MONTHS = 36
_ELSS = re.compile(r"\belss\b|tax saver", re.I)

_EQUITY_HYBRID = re.compile(
    r"aggressive hybrid|arbitrage|equity savings|balanced advantage|dynamic asset allocation", re.I
)


def tax_class(asset_class: str, category: str | None) -> str:
    """equity | debt | other: how a fund's gains are taxed."""
    if asset_class == "equity":
        return "equity"
    if asset_class == "hybrid" and category and _EQUITY_HYBRID.search(category):
        return "equity"
    if asset_class == "debt":
        return "debt"
    return "other"


def lock_in_months(category: str | None, name: str = "") -> int:
    """ELSS units can't be redeemed for 3 years from each purchase."""
    return ELSS_LOCK_MONTHS if any(_ELSS.search(t) for t in (category or "", name)) else 0


def add_months(d: date, months: int) -> date:
    m = d.year * 12 + d.month - 1 + months
    y, mo = divmod(m, 12)
    mo += 1
    # clamp the day (e.g. 31 Jan + 1 month -> 28/29 Feb)
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, mo, day)
        except ValueError:
            continue
    raise ValueError(d)  # pragma: no cover


def lt_months(cls: str, bought: date, sold: date) -> int | None:
    """Months a unit must be held *more than* to be long term; None = never long term."""
    if cls == "equity":
        return 12
    if cls == "debt" and bought >= SPECIFIED_MF_FROM:
        return None
    if cls == "other" and bought >= SPECIFIED_MF_FROM and sold < FOF_RELIEF_FROM:
        return None
    return 24 if sold >= BUDGET_2024 else 36


def is_long_term(cls: str, bought: date, sold: date) -> bool:
    months = lt_months(cls, bought, sold)
    return months is not None and sold > add_months(bought, months)


def long_term_from(cls: str, bought: date, today: date) -> date | None:
    """First day a unit bought on ``bought`` counts as long term, for a sale from ``today`` on."""
    months = lt_months(cls, bought, max(today, BUDGET_2024))
    if months is None:
        return None
    return date.fromordinal(add_months(bought, months).toordinal() + 1)


def fy_of(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def fy_bounds(fy: str) -> tuple[date, date]:
    m = re.fullmatch(r"(\d{4})-(\d{2})", fy)
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise ValueError(f"financial year must look like 2025-26, got {fy!r}")
    start = int(m.group(1))
    return date(start, 4, 1), date(start + 1, 3, 31)


def ltcg_exemption(fy: str) -> float:
    start, _ = fy_bounds(fy)
    return 125_000.0 if start >= date(2024, 4, 1) else 100_000.0


def rate_pct(cls: str, long_term: bool, sold: date) -> float | None:
    """Tax rate in % for a gain; None means the investor's slab rate."""
    new = sold >= BUDGET_2024
    if cls == "equity":
        if long_term:
            return 12.5 if new else 10.0
        return 20.0 if new else 15.0
    if long_term:
        return 12.5 if new else 20.0
    return None


# ------------------------------------------------------------------ FIFO with lot matches


@dataclass(frozen=True)
class Match:
    """Units sold, matched FIFO to the lot they came from."""

    bought: date | None  # None: no purchase on record (the statement starts mid-way)
    sold: date
    units: float
    cost: float
    proceeds: float

    @property
    def gain(self) -> float:
        return self.proceeds - self.cost


@dataclass
class OpenLot:
    bought: date
    units: float
    cost_per_unit: float


def fifo(txns: Iterable[Txn]) -> tuple[list[Match], list[OpenLot]]:
    """Replay one fund's transactions; return each sale's lot matches and the lots still held."""
    queue: deque[OpenLot] = deque()
    matches: list[Match] = []
    for t in sorted(txns, key=lambda t: (t.txn_date, t.txn_type in OUTFLOW_TYPES)):
        if t.txn_type in INFLOW_TYPES and t.units > 0:
            queue.append(OpenLot(t.txn_date, t.units, t.amount / t.units if t.units else t.nav))
        elif t.txn_type in OUTFLOW_TYPES:
            to_sell = abs(t.units)
            price = t.amount / to_sell if to_sell else t.nav
            while to_sell > EPS_UNITS and queue:
                lot = queue[0]
                take = min(lot.units, to_sell)
                matches.append(
                    Match(lot.bought, t.txn_date, take, take * lot.cost_per_unit, take * price)
                )
                lot.units -= take
                to_sell -= take
                if lot.units <= EPS_UNITS:
                    queue.popleft()
            if to_sell > EPS_UNITS:
                matches.append(Match(None, t.txn_date, to_sell, to_sell * price, to_sell * price))
    return matches, list(queue)


# ------------------------------------------------------------------ realised gains


@dataclass(frozen=True)
class Realised:
    """One lot match, classified."""

    fund: str
    cls: str
    bought: date | None
    sold: date
    units: float
    cost: float
    proceeds: float
    long_term: bool
    rate_pct: float | None  # None = slab
    actual_cost: float | None = None  # set when the cost was grandfathered
    fmv_2018: float | None = None  # value of these units on 31 Jan 2018, when grandfathered

    @property
    def gain(self) -> float:
        return self.proceeds - self.cost

    @property
    def grandfathered(self) -> bool:
        return self.fmv_2018 is not None


def needs_grandfather(r: Realised) -> bool:
    return (
        r.cls == "equity" and r.long_term and r.bought is not None and r.bought < GRANDFATHER_BEFORE
    )


def grandfather(r: Realised, nav_2018: float | None) -> Realised:
    """Section 112A cost for equity bought before 1 Feb 2018: max(cost, min(FMV, sale value))."""
    if nav_2018 is None or not needs_grandfather(r):
        return r
    fmv = r.units * nav_2018
    return replace(r, cost=max(r.cost, min(fmv, r.proceeds)), actual_cost=r.cost, fmv_2018=fmv)


def classify(fund: str, cls: str, matches: Iterable[Match]) -> list[Realised]:
    out = []
    for m in matches:
        lt = m.bought is not None and is_long_term(cls, m.bought, m.sold)
        out.append(
            Realised(
                fund, cls, m.bought, m.sold, m.units, m.cost, m.proceeds, lt,
                rate_pct(cls, lt, m.sold),
            )
        )  # fmt: skip
    return out


@dataclass
class Bucket:
    term: str  # short | long
    group: str  # equity | non_equity
    rate_pct: float | None  # None = slab
    gain: float = 0.0  # net of losses within the bucket, before set-off

    def key(self) -> tuple[str, str, float | None]:
        return (self.term, self.group, self.rate_pct)


@dataclass
class GainsResult:
    fy: str
    stcg_equity: float
    ltcg_equity: float
    stcg_slab: float
    ltcg_other: float
    st_losses: float  # positive number: losses available for set-off
    lt_losses: float
    ltcg_exemption: float
    exemption_used: float
    taxable: list[Bucket]  # gain = taxable amount after set-off and exemption
    tax: float
    notes: list[str] = field(default_factory=list)


def compute_gains(rows: Sequence[Realised], fy: str, slab_rate_pct: float) -> GainsResult:
    """Net the year's realised gains, set off losses, apply the equity LTCG exemption, estimate
    the tax (before surcharge and cess)."""
    start, end = fy_bounds(fy)
    year = [r for r in rows if start <= r.sold <= end]
    buckets: dict[tuple[str, str, float | None], Bucket] = {}
    for r in year:
        b = Bucket("long" if r.long_term else "short",
                   "equity" if r.cls == "equity" else "non_equity", r.rate_pct)  # fmt: skip
        buckets.setdefault(b.key(), b).gain += r.gain

    def eff(b: Bucket) -> float:
        return slab_rate_pct if b.rate_pct is None else b.rate_pct

    st_loss = -sum(b.gain for b in buckets.values() if b.term == "short" and b.gain < 0)
    lt_loss = -sum(b.gain for b in buckets.values() if b.term == "long" and b.gain < 0)
    gains = sorted((b for b in buckets.values() if b.gain > 0), key=eff, reverse=True)
    taxable = {b.key(): b.gain for b in gains}

    # long-term losses: long-term gains only, highest rate first
    for b in gains:
        if b.term == "long" and lt_loss > 0:
            used = min(lt_loss, taxable[b.key()])
            taxable[b.key()] -= used
            lt_loss -= used
    # short-term losses: any gain, highest rate first
    for b in gains:
        if st_loss > 0:
            used = min(st_loss, taxable[b.key()])
            taxable[b.key()] -= used
            st_loss -= used

    exemption = ltcg_exemption(fy)
    left = exemption
    for b in gains:
        if b.term == "long" and b.group == "equity" and left > 0:
            used = min(left, taxable[b.key()])
            taxable[b.key()] -= used
            left -= used

    tax = sum(amount * eff(buckets[k]) / 100 for k, amount in taxable.items())

    def total(term: str, group: str, slab: bool | None = None) -> float:
        return sum(
            r.gain
            for r in year
            if r.long_term == (term == "long")
            and (r.cls == "equity") == (group == "equity")
            and (slab is None or (r.rate_pct is None) == slab)
        )

    notes = [
        "estimate before surcharge and 4% cess; slab-rate gains use the slab rate given",
        "losses carried forward from earlier years are not included",
    ]
    if any(r.grandfathered for r in year):
        notes.append(
            "equity bought before 1 Feb 2018 uses the grandfathered cost: the higher of the "
            "actual cost and the lower of the 31 Jan 2018 value and the sale value"
        )
    if any(needs_grandfather(r) and not r.grandfathered for r in year):
        notes.append(
            "equity bought before 1 Feb 2018 may have a higher grandfathered cost; there is no "
            "31 Jan 2018 NAV on record to work it out"
        )
    if any(r.bought is None for r in year):
        notes.append("some units sold have no purchase on record; their gain is taken as zero")
    return GainsResult(
        fy=fy,
        stcg_equity=total("short", "equity"),
        ltcg_equity=total("long", "equity"),
        stcg_slab=total("short", "non_equity", slab=True),
        ltcg_other=total("long", "non_equity"),
        st_losses=-sum(b.gain for b in buckets.values() if b.term == "short" and b.gain < 0),
        lt_losses=-sum(b.gain for b in buckets.values() if b.term == "long" and b.gain < 0),
        ltcg_exemption=exemption,
        exemption_used=exemption - left,
        taxable=[Bucket(k[0], k[1], k[2], v) for k, v in taxable.items() if v > 0.5],
        tax=tax,
        notes=notes,
    )


# ------------------------------------------------------------------ ITR layout (ADR-0026)

#: Schedule CG asks for each kind of gain by when it arose (for advance-tax interest, 234C).
#: (label, last month, last day) of each period; the year starts on 1 April.
ITR_PERIODS = (
    ("Up to 15 Jun", 6, 15),
    ("16 Jun to 15 Sep", 9, 15),
    ("16 Sep to 15 Dec", 12, 15),
    ("16 Dec to 15 Mar", 3, 15),
    ("16 Mar to 31 Mar", 3, 31),
)


def period_index(d: date) -> int:
    """Which ITR_PERIODS entry a sale date falls in."""
    start = d.year if d.month >= 4 else d.year - 1
    for i, (_, month, day) in enumerate(ITR_PERIODS):
        if d <= date(start if month >= 4 else start + 1, month, day):
            return i
    return len(ITR_PERIODS) - 1  # pragma: no cover


@dataclass
class PeriodGains:
    label: str
    stcg_equity: float = 0.0  # 111A
    ltcg_equity: float = 0.0  # 112A
    stcg_slab: float = 0.0
    ltcg_other: float = 0.0  # 112


def quarterly(rows: Sequence[Realised], fy: str) -> list[PeriodGains]:
    """Net gain (losses netted within the bucket) of each kind, by ITR period, before set-off."""
    start, end = fy_bounds(fy)
    out = [PeriodGains(label) for label, _, _ in ITR_PERIODS]
    for r in rows:
        if not start <= r.sold <= end:
            continue
        p = out[period_index(r.sold)]
        if r.cls == "equity":
            if r.long_term:
                p.ltcg_equity += r.gain
            else:
                p.stcg_equity += r.gain
        elif r.long_term:
            p.ltcg_other += r.gain
        else:
            p.stcg_slab += r.gain
    return out


@dataclass
class Row112A:
    """One line of Schedule 112A: long-term equity sales of one fund in the year."""

    isin: str
    units: float = 0.0
    sale_value: float = 0.0
    actual_cost: float = 0.0
    fmv_2018: float | None = None
    cost: float = 0.0  # cost of acquisition after grandfathering
    grandfathered: bool = False

    @property
    def gain(self) -> float:
        return self.sale_value - self.cost


def schedule_112a(rows: Sequence[Realised], fy: str) -> list[Row112A]:
    start, end = fy_bounds(fy)
    out: dict[str, Row112A] = {}
    for r in rows:
        if not (start <= r.sold <= end and r.cls == "equity" and r.long_term):
            continue
        row = out.setdefault(r.fund, Row112A(r.fund))
        row.units += r.units
        row.sale_value += r.proceeds
        row.actual_cost += r.actual_cost if r.actual_cost is not None else r.cost
        row.cost += r.cost
        if r.fmv_2018 is not None:
            row.fmv_2018 = (row.fmv_2018 or 0.0) + r.fmv_2018
            row.grandfathered = True
    return sorted(out.values(), key=lambda x: x.isin)


# ------------------------------------------------------------------ unrealised & harvesting


@dataclass(frozen=True)
class LotView:
    fund: str
    isin: str
    cls: str
    bought: date
    units: float
    cost: float
    value: float
    long_term: bool
    long_term_from: date | None
    locked_until: date | None = None  # ELSS lock-in; None or past = can be sold

    @property
    def gain(self) -> float:
        return self.value - self.cost

    def locked(self, today: date) -> bool:
        return self.locked_until is not None and today < self.locked_until


def lot_views(
    fund: str,
    isin: str,
    cls: str,
    lots: Iterable[OpenLot],
    nav: float,
    today: date,
    lock_months: int = 0,
) -> list[LotView]:
    out = []
    for lot in lots:
        if lot.units <= EPS_UNITS:
            continue
        lt_from = long_term_from(cls, lot.bought, today)
        out.append(
            LotView(
                fund, isin, cls, lot.bought, lot.units, lot.units * lot.cost_per_unit,
                lot.units * nav, lt_from is not None and today >= lt_from, lt_from,
                add_months(lot.bought, lock_months) if lock_months else None,
            )
        )  # fmt: skip
    return out


@dataclass(frozen=True)
class HarvestStep:
    fund: str
    isin: str
    units: float
    amount: float  # sale value at today's NAV
    gain: float  # long-term gain booked


def harvest_plan(
    lots_by_fund: dict[str, list[LotView]], room: float, today: date | None = None
) -> list[HarvestStep]:
    """Book up to ``room`` of long-term equity gains tax-free.

    A sale always takes a fund's oldest units first (FIFO), so for each fund we walk its lots
    from the oldest and stop before the first short-term lot (selling it would create taxable
    short-term gain) or the first lot still in an ELSS lock-in (it can't be sold). Lots at a
    loss are taken too: they lower the net gain booked. Funds with the most long-term gain
    go first; the last lot taken may be partial.
    """
    candidates = []
    for isin, lots in lots_by_fund.items():
        eligible = []
        for lot in sorted(lots, key=lambda x: x.bought):
            if lot.cls != "equity" or not lot.long_term:
                break
            if today is not None and lot.locked(today):
                break
            eligible.append(lot)
        lt_gain = sum(lot.gain for lot in eligible)
        if eligible and lt_gain > 0:
            candidates.append((lt_gain, isin, eligible))
    candidates.sort(key=lambda c: c[0], reverse=True)

    steps: list[HarvestStep] = []
    for _, isin, eligible in candidates:
        if room <= 0.5:
            break
        units = amount = booked = 0.0
        for lot in eligible:
            if booked + lot.gain <= room:
                units += lot.units
                amount += lot.value
                booked += lot.gain
                continue
            per_unit = lot.gain / lot.units
            part = math.floor((room - booked) / per_unit * 1000) / 1000 if per_unit > 0 else 0.0
            if part > 0:
                units += part
                amount += part * lot.value / lot.units
                booked += part * per_unit
            break
        if units > 0 and booked > 0.5:
            steps.append(HarvestStep(eligible[0].fund, isin, units, amount, booked))
            room -= booked
    return steps


def realised_equity_ltcg(rows: Sequence[Realised], fy: str) -> float:
    """Net long-term equity gain already booked this year (before the exemption)."""
    start, end = fy_bounds(fy)
    net = sum(r.gain for r in rows if start <= r.sold <= end and r.long_term and r.cls == "equity")
    return max(0.0, net)


def group_by_fund(rows: Iterable[LotView]) -> dict[str, list[LotView]]:
    out: dict[str, list[LotView]] = defaultdict(list)
    for r in rows:
        out[r.isin].append(r)
    return dict(out)
