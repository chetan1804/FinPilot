"""Deterministic what-if projections: loan prepayment versus investing, and SIP growth (ADR-0016).

Pure functions, no I/O and no LLM: the agent picks the scenario and explains it, these functions
do all of the arithmetic. That keeps numeric grounding intact (every figure in an answer comes from
here) and makes the maths testable against hand-computed values.

Conventions:
- Loan rates are nominal annual rates compounded monthly (how Indian lenders quote EMIs).
- Investment returns are effective annual rates, converted to a monthly rate with (1+r)^(1/12)-1.
- Contributions are made at the end of each month.
- Both options in a comparison spend exactly the same cash every month: the original EMI. Once a
  loan is closed (or its EMI drops), whatever the EMI no longer needs is invested at the same
  return. Without that rule, prepaying would look worse simply because less money was invested.
- Taxes (capital gains, the 24(b) home-loan interest deduction) are not modelled; callers must
  state this as an assumption.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

PrepayMode = Literal["reduce_tenure", "reduce_emi"]

MAX_MONTHS = 40 * 12
_EPS = 1e-9
#: a balance below one paisa is floating-point residue, not money owed
_CLOSED = 0.01


def monthly_rate(annual_pct: float) -> float:
    """Nominal annual loan rate (percent) -> monthly rate."""
    return annual_pct / 100 / 12


def effective_monthly(annual_pct: float) -> float:
    """Effective annual return (percent) -> equivalent monthly rate."""
    return float((1 + annual_pct / 100) ** (1 / 12) - 1)


def emi(principal: float, annual_pct: float, months: int) -> float:
    """Standard EMI for a loan repaid in ``months`` equal instalments."""
    if months <= 0:
        raise ValueError("months must be positive")
    if principal <= 0:
        return 0.0
    r = monthly_rate(annual_pct)
    if r == 0:
        return principal / months
    f = (1 + r) ** months
    return principal * r * f / (f - 1)


@dataclass
class Amortization:
    months: int  # instalments until the balance reaches zero
    total_interest: float
    balances: list[float]  # balance after each month (balances[0] = after month 1)


def amortize(
    principal: float, annual_pct: float, payment: float, max_months: int = 1200
) -> Amortization:
    """Pay ``payment`` monthly until the loan is closed (last payment may be smaller)."""
    r = monthly_rate(annual_pct)
    if principal > _EPS and payment <= principal * r + _EPS:
        raise ValueError("payment does not cover the monthly interest; the loan never closes")
    bal, interest = principal, 0.0
    balances: list[float] = []
    while bal > _CLOSED and len(balances) < max_months:
        i = bal * r
        interest += i
        bal = bal + i - payment
        bal = 0.0 if bal < _CLOSED else bal
        balances.append(bal)
    return Amortization(len(balances), interest, balances)


def months_remaining(principal: float, annual_pct: float, payment: float) -> int:
    return amortize(principal, annual_pct, payment).months


# ------------------------------------------------------------------ prepay vs invest


@dataclass(frozen=True)
class PrepayInputs:
    loan_outstanding: float
    loan_rate_pct: float
    remaining_months: int
    lump_sum: float
    expected_return_pct: float
    years: int
    mode: PrepayMode = "reduce_tenure"
    inflation_pct: float = 0.0
    current_emi: float | None = None  # derived from balance, rate and tenure when not given

    def validate(self) -> None:
        if self.loan_outstanding <= 0:
            raise ValueError("loan_outstanding must be positive")
        if not 0 < self.lump_sum <= self.loan_outstanding:
            raise ValueError("lump_sum must be positive and at most the outstanding loan")
        if not 0 <= self.loan_rate_pct <= 30:
            raise ValueError("loan_rate_pct must be between 0 and 30")
        if not -10 <= self.expected_return_pct <= 30:
            raise ValueError("expected_return_pct must be between -10 and 30")
        if not 1 <= self.remaining_months <= MAX_MONTHS:
            raise ValueError("remaining_months must be between 1 and 480")
        if not 1 <= self.years <= 40:
            raise ValueError("years must be between 1 and 40")
        if not 0 <= self.inflation_pct <= 15:
            raise ValueError("inflation_pct must be between 0 and 15")


@dataclass
class Path:
    """One option simulated month by month over the horizon."""

    investments: list[float] = field(default_factory=list)  # value at the end of each month
    balances: list[float] = field(default_factory=list)  # loan balance at the end of each month
    interest_paid: float = 0.0
    invested: float = 0.0  # cash put into investments (lump sum + freed EMI)
    loan_closed_month: int | None = None

    def net_worth(self, month: int) -> float:
        """Investments minus loan balance after ``month`` months (month >= 1)."""
        return self.investments[month - 1] - self.balances[month - 1]


def _simulate(
    balance: float,
    loan_rate_pct: float,
    loan_payment: float,
    budget: float,
    initial_investment: float,
    return_pct: float,
    months: int,
) -> Path:
    """Spend ``budget`` every month: the loan payment first, the rest is invested."""
    rl, ri = monthly_rate(loan_rate_pct), effective_monthly(return_pct)
    p = Path(invested=initial_investment)
    inv = initial_investment
    for m in range(1, months + 1):
        pay = 0.0
        if balance > _CLOSED:
            interest = balance * rl
            p.interest_paid += interest
            pay = min(loan_payment, balance + interest)
            balance = balance + interest - pay
            if balance < _CLOSED:
                balance = 0.0
                p.loan_closed_month = m
        contribution = max(0.0, budget - pay)
        inv = inv * (1 + ri) + contribution
        p.invested += contribution
        p.investments.append(inv)
        p.balances.append(balance)
    return p


@dataclass
class PrepayResult:
    inputs: PrepayInputs
    current_emi: float
    new_emi: float  # EMI after prepaying (equals current_emi for reduce_tenure)
    months_after_prepay: int  # remaining tenure after prepaying
    months_saved: int
    interest_full_term_no_prepay: float
    interest_full_term_prepay: float
    interest_saved: float
    prepay: Path
    invest: Path
    breakeven_return_pct: float | None

    @property
    def horizon_months(self) -> int:
        return self.inputs.years * 12

    def yearly(self) -> list[tuple[int, float, float]]:
        """(year, net worth if prepaying, net worth if investing) at each year end."""
        return [
            (y, self.prepay.net_worth(y * 12), self.invest.net_worth(y * 12))
            for y in range(1, self.inputs.years + 1)
        ]


def _paths(i: PrepayInputs, current: float, return_pct: float) -> tuple[Path, Path, float]:
    months = i.years * 12
    reduced = i.loan_outstanding - i.lump_sum
    if i.mode == "reduce_emi":
        new = emi(reduced, i.loan_rate_pct, i.remaining_months) if reduced > _EPS else 0.0
    else:
        new = current
    prepay = _simulate(reduced, i.loan_rate_pct, new, current, 0.0, return_pct, months)
    invest = _simulate(
        i.loan_outstanding, i.loan_rate_pct, current, current, i.lump_sum, return_pct, months
    )
    return prepay, invest, new


def _gap(i: PrepayInputs, current: float, return_pct: float) -> float:
    prepay, invest, _ = _paths(i, current, return_pct)
    m = i.years * 12
    return invest.net_worth(m) - prepay.net_worth(m)


def breakeven_return(
    i: PrepayInputs, current: float, lo: float = -10.0, hi: float = 30.0
) -> float | None:
    """The annual return at which both options end the horizon with the same net worth.

    Above it investing finishes ahead, below it prepaying does. None if one option wins at every
    return in [lo, hi].
    """
    g_lo, g_hi = _gap(i, current, lo), _gap(i, current, hi)
    if g_lo * g_hi > 0:
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        g = _gap(i, current, mid)
        if (g < 0) == (g_lo < 0):
            lo, g_lo = mid, g
        else:
            hi = mid
    return (lo + hi) / 2


def prepay_vs_invest(i: PrepayInputs) -> PrepayResult:
    i.validate()
    current = i.current_emi or emi(i.loan_outstanding, i.loan_rate_pct, i.remaining_months)
    full_no = amortize(i.loan_outstanding, i.loan_rate_pct, current)
    prepay, invest, new = _paths(i, current, i.expected_return_pct)
    reduced = i.loan_outstanding - i.lump_sum
    if reduced <= _EPS:
        after, interest_prepay = 0, 0.0
    else:
        full_pre = amortize(reduced, i.loan_rate_pct, new)
        after, interest_prepay = full_pre.months, full_pre.total_interest
    return PrepayResult(
        inputs=i,
        current_emi=current,
        new_emi=new if reduced > _EPS else 0.0,
        months_after_prepay=after,
        months_saved=full_no.months - after,
        interest_full_term_no_prepay=full_no.total_interest,
        interest_full_term_prepay=interest_prepay,
        interest_saved=full_no.total_interest - interest_prepay,
        prepay=prepay,
        invest=invest,
        breakeven_return_pct=breakeven_return(i, current),
    )


# ------------------------------------------------------------------ SIP


@dataclass(frozen=True)
class SipInputs:
    monthly_amount: float
    expected_return_pct: float
    years: int
    annual_step_up_pct: float = 0.0
    initial_lump_sum: float = 0.0
    inflation_pct: float = 0.0

    def validate(self) -> None:
        if self.monthly_amount <= 0 and self.initial_lump_sum <= 0:
            raise ValueError("monthly_amount or initial_lump_sum must be positive")
        if self.monthly_amount < 0 or self.initial_lump_sum < 0:
            raise ValueError("amounts cannot be negative")
        if not -10 <= self.expected_return_pct <= 30:
            raise ValueError("expected_return_pct must be between -10 and 30")
        if not 1 <= self.years <= 40:
            raise ValueError("years must be between 1 and 40")
        if not 0 <= self.annual_step_up_pct <= 50:
            raise ValueError("annual_step_up_pct must be between 0 and 50")
        if not 0 <= self.inflation_pct <= 15:
            raise ValueError("inflation_pct must be between 0 and 15")


@dataclass
class SipYear:
    year: int
    invested: float  # cumulative cash put in
    value: float  # portfolio value at year end


@dataclass
class SipResult:
    inputs: SipInputs
    years: list[SipYear]

    @property
    def final(self) -> SipYear:
        return self.years[-1]


def sip(i: SipInputs) -> SipResult:
    i.validate()
    r = effective_monthly(i.expected_return_pct)
    value = invested = i.initial_lump_sum
    monthly = i.monthly_amount
    out: list[SipYear] = []
    for year in range(1, i.years + 1):
        for _ in range(12):
            value = value * (1 + r) + monthly
            invested += monthly
        out.append(SipYear(year, invested, value))
        monthly *= 1 + i.annual_step_up_pct / 100
    return SipResult(i, out)


def real_value(nominal: float, inflation_pct: float, years: float) -> float:
    """Today's-money value of an amount ``years`` from now."""
    return nominal / math.pow(1 + inflation_pct / 100, years)
