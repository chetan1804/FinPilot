"""Goal-based SIP planning (ADR-0022): the inverse of the SIP projection.

Conventions match ``app.sim.projections.sip``:
- monthly compounding at the effective monthly rate of the annual return;
- each instalment invested at the month end;
- the SIP raised by the step-up percentage every 12 months.

A goal's target is in today's money and grows with inflation to the target date. Everything
here is an illustration under stated assumptions, never a forecast. Floats throughout; callers
round to whole rupees at the boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.sim.projections import effective_monthly

MAX_MONTHS = 480  # 40 years: beyond this a goal is "not within 40 years at this SIP"
CLOSE_PCT = 90.0  # projected at 90% or more of the target counts as "close"

Status = Literal["reached", "on_track", "close", "behind", "overdue", "no_date"]


def months_until(start: date, end: date) -> int:
    """Whole months from ``start`` to ``end``; a partial month does not count."""
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(months, 0)


def inflate(amount: float, inflation_pct: float, months: int) -> float:
    """Today's ``amount`` in money of ``months`` from now."""
    return float(amount * (1 + inflation_pct / 100) ** (months / 12))


def grow(lump: float, return_pct: float, months: int) -> float:
    return float(lump * (1 + effective_monthly(return_pct)) ** months)


def sip_value(monthly: float, return_pct: float, months: int, step_up_pct: float = 0.0) -> float:
    """Value after ``months`` of a SIP starting at ``monthly``, raised yearly by ``step_up_pct``."""
    r = effective_monthly(return_pct)
    value, instalment = 0.0, monthly
    for k in range(months):
        if k and k % 12 == 0:
            instalment *= 1 + step_up_pct / 100
        value = value * (1 + r) + instalment
    return value


def required_sip(
    target: float, corpus: float, return_pct: float, months: int, step_up_pct: float = 0.0
) -> float:
    """First-year monthly SIP that, with ``corpus`` growing alongside, reaches ``target`` in
    ``months``. Zero when the corpus alone gets there."""
    gap = target - grow(corpus, return_pct, months)
    if gap <= 0:
        return 0.0
    if months <= 0:
        return float("inf")
    return gap / sip_value(1.0, return_pct, months, step_up_pct)


def months_to_reach(
    target_today: float,
    inflation_pct: float,
    corpus: float,
    monthly: float,
    return_pct: float,
    step_up_pct: float = 0.0,
) -> int | None:
    """Months until the corpus plus the SIP catch a target that keeps rising with inflation.
    ``None`` if that takes longer than ``MAX_MONTHS``."""
    r = effective_monthly(return_pct)
    value, instalment = corpus, monthly
    for k in range(MAX_MONTHS + 1):
        if value >= inflate(target_today, inflation_pct, k):
            return k
        if k and k % 12 == 0:
            instalment *= 1 + step_up_pct / 100
        value = value * (1 + r) + instalment
    return None


@dataclass(frozen=True)
class GoalInputs:
    target_today: float
    target_date: date | None
    corpus: float  # what is set aside for the goal today
    monthly_sip: float  # what currently goes in every month
    return_pct: float
    inflation_pct: float
    step_up_pct: float = 0.0


@dataclass(frozen=True)
class GoalPlan:
    months: int | None
    target_future: float
    corpus_future: float
    sip_future: float
    projected: float
    required_sip: float
    extra_sip: float
    progress_pct: float  # projected value as a share of the target at the date
    funded_pct: float  # today's corpus as a share of today's target
    status: Status
    months_to_reach: int | None


def plan(i: GoalInputs, today: date) -> GoalPlan:
    funded = i.corpus / i.target_today * 100 if i.target_today else 0.0
    reach = months_to_reach(
        i.target_today, i.inflation_pct, i.corpus, i.monthly_sip, i.return_pct, i.step_up_pct
    )
    if i.target_date is None:
        status: Status = "reached" if i.corpus >= i.target_today else "no_date"
        return GoalPlan(
            None, i.target_today, i.corpus, 0.0, i.corpus, 0.0, 0.0,
            min(funded, 999.0), funded, status, reach,
        )  # fmt: skip
    months = months_until(today, i.target_date)
    target = inflate(i.target_today, i.inflation_pct, months)
    corpus_future = grow(i.corpus, i.return_pct, months)
    sip_future = sip_value(i.monthly_sip, i.return_pct, months, i.step_up_pct)
    projected = corpus_future + sip_future
    need = required_sip(target, i.corpus, i.return_pct, months, i.step_up_pct)
    progress = projected / target * 100 if target else 0.0
    if i.corpus >= target:
        status = "reached"
    elif months == 0:
        status = "overdue"
    elif progress >= 100:
        status = "on_track"
    elif progress >= CLOSE_PCT:
        status = "close"
    else:
        status = "behind"
    extra = max(need - i.monthly_sip, 0.0) if need != float("inf") else float("inf")
    return GoalPlan(
        months, target, corpus_future, sip_future, projected, need, extra,
        min(progress, 999.0), funded, status, reach,
    )  # fmt: skip
