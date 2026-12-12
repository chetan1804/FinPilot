"""Retirement planning (ADR-0023): the corpus a retirement needs, and whether savings get there.

Conventions match ``app.sim.goals`` and ``app.sim.projections``: monthly compounding at the
effective monthly rate of an annual return; expenses rise with inflation every month.
- **Before retirement:** each asset grows at its own rate (EPF and PPF at their interest rate,
  funds and NPS at the assumed pre-retirement return). The monthly SIP is raised by the step-up
  every 12 months.
- **In retirement:** expenses are withdrawn at the start of each month and the rest earns the
  post-retirement return.

The corpus needed is the present value, at retirement, of those inflating withdrawals. All of
it is an illustration under stated assumptions, never a forecast.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.sim.goals import CLOSE_PCT, grow, inflate, required_sip, sip_value
from app.sim.projections import effective_monthly

Status = Literal["reached", "on_track", "close", "behind", "retired"]
MAX_AGE = 100


def monthly_inflation(inflation_pct: float) -> float:
    return float((1 + inflation_pct / 100) ** (1 / 12) - 1)


def corpus_needed(
    monthly_expense: float, inflation_pct: float, return_pct: float, months: int
) -> float:
    """Present value at retirement of ``months`` withdrawals starting at ``monthly_expense``."""
    r, g = effective_monthly(return_pct), monthly_inflation(inflation_pct)
    total, expense, discount = 0.0, monthly_expense, 1.0
    for _ in range(months):
        total += expense / discount
        expense *= 1 + g
        discount *= 1 + r
    return total


def months_lasting(
    corpus: float, monthly_expense: float, inflation_pct: float, return_pct: float, cap: int
) -> int | None:
    """Months a corpus pays inflating withdrawals; ``None`` if it outlasts ``cap`` months."""
    r, g = effective_monthly(return_pct), monthly_inflation(inflation_pct)
    expense = monthly_expense
    for k in range(cap):
        if corpus < expense:
            return k
        corpus = (corpus - expense) * (1 + r)
        expense *= 1 + g
    return None


@dataclass(frozen=True)
class Asset:
    value: float
    rate_pct: float  # its own growth rate until retirement


@dataclass(frozen=True)
class RetirementInputs:
    age: int
    retire_age: int
    life_expectancy: int
    monthly_expenses: float  # today's money
    inflation_pct: float
    pre_return_pct: float
    post_return_pct: float
    step_up_pct: float = 0.0
    monthly_sip: float = 0.0
    assets: tuple[Asset, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class RetirementPlan:
    months_to_retire: int
    months_in_retirement: int
    expenses_at_retirement: float
    corpus_needed: float
    corpus_today: float
    corpus_future: float
    sip_future: float
    projected: float
    required_sip: float
    extra_sip: float
    progress_pct: float
    status: Status
    lasts_until_age: float | None  # None: lasts past MAX_AGE


def plan(i: RetirementInputs) -> RetirementPlan:
    to_retire = max(i.retire_age - i.age, 0) * 12
    in_retirement = max(i.life_expectancy - max(i.retire_age, i.age), 1) * 12
    expenses = inflate(i.monthly_expenses, i.inflation_pct, to_retire)
    need = corpus_needed(expenses, i.inflation_pct, i.post_return_pct, in_retirement)
    today = sum(a.value for a in i.assets)
    future = sum(grow(a.value, a.rate_pct, to_retire) for a in i.assets)
    sip_future = sip_value(i.monthly_sip, i.pre_return_pct, to_retire, i.step_up_pct)
    projected = future + sip_future
    if to_retire:
        # the gap after the assets grow, closed by a SIP at the pre-retirement return
        required = required_sip(need - future, 0.0, i.pre_return_pct, to_retire, i.step_up_pct)
    else:
        required = 0.0
    progress = projected / need * 100 if need else 0.0
    status: Status
    if not to_retire:
        status = "retired"
    elif future >= need:
        status = "reached"
    elif progress >= 100:
        status = "on_track"
    elif progress >= CLOSE_PCT:
        status = "close"
    else:
        status = "behind"
    cap = (MAX_AGE - max(i.retire_age, i.age)) * 12
    lasting = months_lasting(projected, expenses, i.inflation_pct, i.post_return_pct, cap)
    lasts = None if lasting is None else max(i.retire_age, i.age) + lasting / 12
    return RetirementPlan(
        months_to_retire=to_retire,
        months_in_retirement=in_retirement,
        expenses_at_retirement=expenses,
        corpus_needed=need,
        corpus_today=today,
        corpus_future=future,
        sip_future=sip_future,
        projected=projected,
        required_sip=required,
        extra_sip=max(required - i.monthly_sip, 0.0),
        progress_pct=min(progress, 999.0),
        status=status,
        lasts_until_age=lasts,
    )
