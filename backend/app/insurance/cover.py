"""Insurance check maths (ADR-0025). Pure: no I/O.

Life cover follows the income-replacement rule of thumb: enough to replace ``multiple`` years
of income and clear every loan, less the savings the family could draw on. Health cover is
compared with a target the user sets. Results are facts about cover, never product picks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

FREQUENCY_PER_YEAR = {"monthly": 12, "quarterly": 4, "half_yearly": 2, "yearly": 1}
#: Life cover at or above this share of the need counts as "close" rather than "short".
CLOSE_SHARE = 0.75

LifeStatus = Literal["covered", "close", "short", "none", "not_needed", "no_income"]
HealthStatus = Literal["covered", "employer_only", "short", "none"]


@dataclass(frozen=True)
class Policy:
    kind: Literal["term", "health", "life", "accident"]
    cover: float
    premium: float
    frequency: str
    employer: bool = False


@dataclass(frozen=True)
class LifeCheck:
    status: LifeStatus
    need: float  # 0 when not needed or income unknown
    income_part: float
    loans: float
    savings: float
    have: float
    gap: float
    share: float | None  # have / need


@dataclass(frozen=True)
class HealthCheck:
    status: HealthStatus
    target: float
    personal: float
    employer: float
    gap: float


def yearly_premium(p: Policy) -> float:
    return p.premium * FREQUENCY_PER_YEAR[p.frequency]


def life_check(
    policies: list[Policy],
    income: float | None,
    multiple: int,
    loans: float,
    savings: float,
    dependents: int,
) -> LifeCheck:
    """Life cover against need = multiple x income + loans - savings (never below zero).

    Term and other life policies count at their sum assured. Accident cover pays only on
    accidental death, so it doesn't count. With no dependents and no loans nobody relies on
    the income, so cover is "not_needed".
    """
    have = sum(p.cover for p in policies if p.kind in ("term", "life"))
    if dependents == 0 and loans <= 0:
        return LifeCheck("not_needed", 0.0, 0.0, loans, savings, have, 0.0, None)
    if not income:
        return LifeCheck("no_income", 0.0, 0.0, loans, savings, have, 0.0, None)
    income_part = multiple * income
    need = max(0.0, income_part + loans - savings)
    gap = max(0.0, need - have)
    share = have / need if need else None
    status: LifeStatus
    if need == 0 or have >= need:
        status = "covered"
    elif have == 0:
        status = "none"
    elif have >= CLOSE_SHARE * need:
        status = "close"
    else:
        status = "short"
    return LifeCheck(status, need, income_part, loans, savings, have, gap, share)


def health_check(policies: list[Policy], target: float) -> HealthCheck:
    """Health cover against ``target``. Employer group cover counts, but a plan that rests on
    it alone is flagged: it ends with the job, often when cover is hardest to buy."""
    personal = sum(p.cover for p in policies if p.kind == "health" and not p.employer)
    employer = sum(p.cover for p in policies if p.kind == "health" and p.employer)
    total = personal + employer
    status: HealthStatus
    if total == 0:
        status = "none"
    elif total < target:
        status = "short"
    elif personal == 0:
        status = "employer_only"
    else:
        status = "covered"
    return HealthCheck(status, target, personal, employer, max(0.0, target - total))
