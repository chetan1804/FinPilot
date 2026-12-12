"""Portfolio health check (ADR-0021): facts about the funds a user holds, not advice.

- overlap between two funds: the share of holdings they have in common, the sum over shared
  stocks of the smaller weight (the usual "portfolio overlap" measure), on disclosed top holdings;
- look-through exposure: each stock's rupee value across the equity funds (value x weight);
- what a regular plan costs against the same fund's direct plan: the gap in expense ratio,
  compounded over a horizon at an assumed gross return;
- checks that turn these into findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations

OVERLAP_NOTE_PCT = 25.0
OVERLAP_HIGH_PCT = 40.0
STOCK_CONCENTRATION_PCT = 8.0
#: Gross return assumed for the cost projection, % a year, by asset class (not a forecast).
ASSUMED_RETURN_PCT = {"equity": 12.0, "hybrid": 10.0, "debt": 7.0, "gold": 8.0, "other": 8.0}
HORIZON_YEARS = 10


@dataclass(frozen=True)
class Fund:
    isin: str
    name: str
    category: str | None
    asset_class: str
    plan: str | None
    value: float
    expense_ratio_pct: float | None
    #: holding -> (sector, weight % of the fund)
    holdings: dict[str, tuple[str | None, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Exposure:
    holding: str
    sector: str | None
    value: float
    pct: float  # of the value of the equity funds that disclose holdings
    funds: int


@dataclass(frozen=True)
class Overlap:
    a: str
    b: str
    pct: float
    common: int


@dataclass(frozen=True)
class DirectSaving:
    isin: str
    name: str
    direct_isin: str
    direct_name: str
    value: float
    regular_ter: float
    direct_ter: float
    cost_per_year: float  # extra expense on today's value, a year
    horizon_years: int
    assumed_return_pct: float
    horizon_difference: float  # extra value the direct plan would have after the horizon


def overlap(a: Fund, b: Fund) -> Overlap:
    common = set(a.holdings) & set(b.holdings)
    pct = sum(min(a.holdings[h][1], b.holdings[h][1]) for h in common)
    return Overlap(a.isin, b.isin, round(pct, 1), len(common))


def overlaps(funds: list[Fund]) -> list[Overlap]:
    out = [overlap(a, b) for a, b in combinations([f for f in funds if f.holdings], 2)]
    return sorted((o for o in out if o.common), key=lambda o: -o.pct)


EQUITY_LIKE = {"equity", "hybrid"}


def equity_funds(funds: list[Fund]) -> list[Fund]:
    return [f for f in funds if f.asset_class in EQUITY_LIKE and f.holdings]


def exposures(funds: list[Fund]) -> list[Exposure]:
    """Each stock's value across the equity and hybrid funds (debt and gold funds hold bonds and
    gold, which aren't stock concentration)."""
    funds = equity_funds(funds)
    covered = sum(f.value for f in funds)
    agg: dict[str, list[float]] = {}
    sectors: dict[str, str | None] = {}
    for f in funds:
        for h, (sector, w) in f.holdings.items():
            row = agg.setdefault(h, [0.0, 0.0])
            row[0] += f.value * w / 100
            row[1] += 1
            sectors[h] = sector
    rows = [
        Exposure(h, sectors[h], v, round(v / covered * 100, 2) if covered else 0.0, int(n))
        for h, (v, n) in agg.items()
    ]
    return sorted(rows, key=lambda e: -e.value)


def sector_split(funds: list[Fund]) -> list[tuple[str, float]]:
    agg: dict[str, float] = {}
    for e in exposures(funds):
        agg[e.sector or "Other"] = agg.get(e.sector or "Other", 0.0) + e.value
    return sorted(agg.items(), key=lambda kv: -kv[1])


_PLAN = re.compile(r"\bregular\b", re.IGNORECASE)


def direct_twin_name(name: str) -> str | None:
    """The direct plan's name for a regular plan's name, or None if it isn't a regular plan."""
    if not _PLAN.search(name):
        return None
    return _PLAN.sub("Direct", name, count=1)


def projected_difference(value: float, gross_pct: float, ter_lo: float, ter_hi: float,
                         years: int) -> float:  # fmt: skip
    """Extra value after `years` from paying ter_lo instead of ter_hi on `value`."""
    lo = value * (1 + (gross_pct - ter_lo) / 100) ** years
    hi = value * (1 + (gross_pct - ter_hi) / 100) ** years
    return lo - hi


def direct_saving(regular: Fund, direct: Fund) -> DirectSaving | None:
    if regular.expense_ratio_pct is None or direct.expense_ratio_pct is None:
        return None
    gap = regular.expense_ratio_pct - direct.expense_ratio_pct
    if gap <= 0:
        return None
    gross = ASSUMED_RETURN_PCT.get(regular.asset_class, 8.0)
    return DirectSaving(
        isin=regular.isin,
        name=regular.name,
        direct_isin=direct.isin,
        direct_name=direct.name,
        value=regular.value,
        regular_ter=regular.expense_ratio_pct,
        direct_ter=direct.expense_ratio_pct,
        cost_per_year=regular.value * gap / 100,
        horizon_years=HORIZON_YEARS,
        assumed_return_pct=gross,
        horizon_difference=projected_difference(
            regular.value, gross, direct.expense_ratio_pct, regular.expense_ratio_pct,
            HORIZON_YEARS,
        ),
    )  # fmt: skip


def weighted_ter(funds: list[Fund]) -> tuple[float | None, float]:
    """(value-weighted expense ratio %, share of value with a known expense ratio %)."""
    known = [f for f in funds if f.expense_ratio_pct is not None]
    total = sum(f.value for f in funds)
    known_value = sum(f.value for f in known)
    if not known_value:
        return None, 0.0
    ter = sum(f.value * (f.expense_ratio_pct or 0) for f in known) / known_value
    return ter, known_value / total * 100 if total else 0.0


def subcategory(category: str | None) -> str | None:
    """'Equity Scheme - Flexi Cap Fund' -> 'Flexi Cap Fund'."""
    if not category:
        return None
    return category.split(" - ", 1)[-1].strip() or None


def same_category(funds: list[Fund]) -> dict[str, list[Fund]]:
    groups: dict[str, list[Fund]] = {}
    for f in funds:
        sub = subcategory(f.category)
        if sub and f.asset_class in {"equity", "hybrid"}:
            groups.setdefault(sub, []).append(f)
    return {k: v for k, v in groups.items() if len(v) > 1}
