"""Emergency fund check (ADR-0026). Pure functions, no I/O.

How many months of spending and loan EMIs the money you can reach within a few days would
cover, against a target. Reachable money, in tiers:

- ``instant``: bank balances;
- ``days``: debt funds that redeem in a day or two at a steady value (liquid, overnight, money
  market, ultra short, low and short duration);
- ``fd``: fixed deposits, which can be broken early for a small interest penalty.

Equity funds, stocks, gold, property, PPF, EPF and NPS are left out: they can fall just when
the money is needed, or can't be taken out at short notice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Tier = Literal["instant", "days", "fd"]
Status = Literal["enough", "partial", "low", "no_spending"]

TIER_LABELS: dict[Tier, str] = {
    "instant": "Bank balance (today)",
    "days": "Liquid and short-term debt funds (1 to 2 days)",
    "fd": "Fixed deposits (break early, small penalty)",
}
BASE_MONTHS = 6
DEPENDENT_MONTHS = 9
LOW_MONTHS = 3

_LIQUID_DEBT = re.compile(
    r"\b(liquid|overnight|money market|ultra short|low duration|short duration)\b", re.I
)


def is_liquid_fund(asset_class: str, category: str | None, name: str = "") -> bool:
    return asset_class == "debt" and any(_LIQUID_DEBT.search(t) for t in (category or "", name))


def default_target(dependents: int) -> int:
    """6 months; 9 when someone relies on your income."""
    return DEPENDENT_MONTHS if dependents > 0 else BASE_MONTHS


@dataclass(frozen=True)
class Source:
    tier: Tier
    name: str
    value: float


@dataclass(frozen=True)
class Check:
    status: Status
    monthly_need: float
    target_months: int
    target: float
    have: float
    months: float | None  # None when there is no spending to divide by
    gap: float  # how much short of the target; 0 when enough
    surplus: float  # how much above the target; 0 when short
    by_tier: dict[Tier, float]


def check(sources: list[Source], monthly_need: float, target_months: int) -> Check:
    if target_months < 1:
        raise ValueError("target_months must be at least 1")
    by_tier: dict[Tier, float] = dict.fromkeys(TIER_LABELS, 0.0)
    for s in sources:
        by_tier[s.tier] += max(s.value, 0.0)
    have = sum(by_tier.values())
    if monthly_need <= 0:
        return Check("no_spending", 0.0, target_months, 0.0, have, None, 0.0, 0.0, by_tier)
    target = monthly_need * target_months
    months = have / monthly_need
    if months >= target_months:
        status: Status = "enough"
    elif months >= LOW_MONTHS:
        status = "partial"
    else:
        status = "low"
    return Check(
        status, monthly_need, target_months, target, have, months,
        max(target - have, 0.0), max(have - target, 0.0), by_tier,
    )  # fmt: skip
