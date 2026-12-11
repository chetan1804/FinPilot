"""What-if simulator tools (ADR-0016): projections from app.sim plus the user's real cash flow.

The tools take every assumption as an argument and echo it back, so the agent can state exactly
what an illustration assumes. They never recommend; they show both outcomes and the breakeven.
Projections compute in float (fractional powers) and are rounded to whole rupees here, at the
boundary; ledger money elsewhere stays Decimal.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.clock import today
from app.core.money import InrAmount
from app.schemas.simulation import (
    CashFlow,
    CashFlowMonth,
    NetWorthPoint,
    PrepayAssumptions,
    PrepayVsInvest,
    SipAssumptions,
    SipPoint,
    SipProjection,
)
from app.services.analytics import AnalyticsService
from app.sim.projections import PrepayInputs, SipInputs, prepay_vs_invest, real_value, sip
from app.tools.base import Tool, ToolContext, ToolError

DISCLAIMER = (
    "An illustration under the stated assumptions, not a recommendation or a forecast. Returns "
    "are not guaranteed; taxes and costs are not modelled."
)
DEFAULT_RETURN_NOTE = "expected return is an assumption, not a promise; try other values"


def rupees(value: float) -> Decimal:
    return Decimal(round(value))


def pct(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


# ------------------------------------------------------------------ prepay vs invest


class PrepayArgs(BaseModel):
    loan_outstanding: InrAmount | None = Field(
        default=None, gt=0, description="Loan principal still owed today, in rupees."
    )
    loan_rate_pct: Decimal | None = Field(
        default=None, ge=0, le=30, description="Annual interest rate of the loan, e.g. 8.5."
    )
    remaining_years: Decimal | None = Field(
        default=None,
        gt=0,
        le=40,
        description="Years left to repay the loan, e.g. 15 for '15 years left'. Required.",
    )
    current_emi: InrAmount | None = Field(
        default=None, gt=0, description="Current EMI if the user knows it; else it is derived."
    )
    lump_sum: InrAmount = Field(gt=0, description="Money available to prepay or invest, in rupees.")
    expected_return_pct: Decimal = Field(
        default=Decimal(12),
        ge=-10,
        le=30,
        description="Assumed annual return if invested. Use the user's figure when they give one.",
    )
    years: int = Field(default=10, ge=1, le=40, description="Horizon to compare at, in years.")
    mode: Literal["reduce_tenure", "reduce_emi"] = Field(
        default="reduce_tenure",
        description="After prepaying, keep the EMI and finish sooner, or keep the tenure and "
        "lower the EMI.",
    )
    inflation_pct: Decimal = Field(default=Decimal(6), ge=0, le=15)

    @property
    def remaining_months(self) -> int | None:
        return None if self.remaining_years is None else round(float(self.remaining_years) * 12)


def build_prepay_vs_invest(args: PrepayArgs) -> PrepayVsInvest:
    """Shared by the agent tool and the REST endpoint behind the UI's assumption sliders."""
    missing = [
        name
        for name, value in (
            ("loan_outstanding", args.loan_outstanding),
            ("loan_rate_pct", args.loan_rate_pct),
            ("remaining_years", args.remaining_years),
        )
        if value is None
    ]
    if missing:
        raise ToolError(
            "missing_loan_details",
            f"need {', '.join(missing)} to simulate the loan",
            hint="first re-read the user's message: if they stated it (e.g. '15 years left'), call "
            "the tool again with it; only if they did not, ask them for it. Never guess.",
        )
    assert args.loan_outstanding is not None
    assert args.loan_rate_pct is not None
    remaining_months = args.remaining_months
    assert remaining_months is not None
    inputs = PrepayInputs(
        loan_outstanding=float(args.loan_outstanding),
        loan_rate_pct=float(args.loan_rate_pct),
        remaining_months=remaining_months,
        lump_sum=float(args.lump_sum),
        expected_return_pct=float(args.expected_return_pct),
        years=args.years,
        mode=args.mode,
        inflation_pct=float(args.inflation_pct),
        current_emi=float(args.current_emi) if args.current_emi else None,
    )
    try:
        r = prepay_vs_invest(inputs)
    except ValueError as exc:
        raise ToolError("invalid_scenario", str(exc)) from exc

    months = r.horizon_months
    prepay_nw, invest_nw = r.prepay.net_worth(months), r.invest.net_worth(months)
    gap = invest_nw - prepay_nw
    ahead: Literal["prepay", "invest", "equal"] = (
        "equal" if abs(gap) < 1 else "invest" if gap > 0 else "prepay"
    )
    notes = [
        "both options spend the same cash each month: the current EMI; any EMI no longer needed "
        "is invested at the same return",
        DEFAULT_RETURN_NOTE,
        "loan interest compounds monthly; investment return is an effective annual rate",
        "capital-gains tax and the home-loan interest deduction (24b) are not modelled",
    ]
    return PrepayVsInvest(
        assumptions=PrepayAssumptions(
            loan_outstanding=rupees(inputs.loan_outstanding),
            loan_rate_pct=pct(inputs.loan_rate_pct),
            remaining_months=inputs.remaining_months,
            current_emi=rupees(r.current_emi),
            lump_sum=rupees(inputs.lump_sum),
            expected_return_pct=pct(inputs.expected_return_pct),
            inflation_pct=pct(inputs.inflation_pct),
            years=inputs.years,
            mode=inputs.mode,
            notes=notes,
        ),
        new_emi=rupees(r.new_emi),
        remaining_months_after_prepay=r.months_after_prepay,
        months_saved=r.months_saved,
        interest_saved=rupees(r.interest_saved),
        net_worth_prepay=rupees(prepay_nw),
        net_worth_invest=rupees(invest_nw),
        difference=rupees(abs(gap)),
        ahead_at_assumed_return=ahead,
        breakeven_return_pct=pct(r.breakeven_return_pct)
        if r.breakeven_return_pct is not None
        else None,
        net_worth_prepay_today_money=rupees(
            real_value(prepay_nw, inputs.inflation_pct, inputs.years)
        ),
        net_worth_invest_today_money=rupees(
            real_value(invest_nw, inputs.inflation_pct, inputs.years)
        ),
        loan_closed_in_month_if_prepay=r.prepay.loan_closed_month,
        loan_closed_in_month_if_invest=r.invest.loan_closed_month,
        yearly=[
            NetWorthPoint(year=y, prepay=rupees(a), invest=rupees(b)) for y, a, b in r.yearly()
        ],
        disclaimer=DISCLAIMER,
    )


async def simulate_prepay_vs_invest(ctx: ToolContext, args: PrepayArgs) -> PrepayVsInvest:
    return build_prepay_vs_invest(args)


# ------------------------------------------------------------------ SIP


class SipArgs(BaseModel):
    monthly_amount: InrAmount = Field(default=Decimal(0), ge=0, description="Monthly SIP, rupees.")
    initial_lump_sum: InrAmount = Field(default=Decimal(0), ge=0)
    expected_return_pct: Decimal = Field(default=Decimal(12), ge=-10, le=30)
    years: int = Field(default=10, ge=1, le=40)
    annual_step_up_pct: Decimal = Field(
        default=Decimal(0), ge=0, le=50, description="Raise the SIP by this % every year."
    )
    inflation_pct: Decimal = Field(default=Decimal(6), ge=0, le=15)


def build_sip(args: SipArgs) -> SipProjection:
    inputs = SipInputs(
        monthly_amount=float(args.monthly_amount),
        expected_return_pct=float(args.expected_return_pct),
        years=args.years,
        annual_step_up_pct=float(args.annual_step_up_pct),
        initial_lump_sum=float(args.initial_lump_sum),
        inflation_pct=float(args.inflation_pct),
    )
    try:
        r = sip(inputs)
    except ValueError as exc:
        raise ToolError("invalid_scenario", str(exc)) from exc
    final = r.final
    return SipProjection(
        assumptions=SipAssumptions(
            monthly_amount=rupees(inputs.monthly_amount),
            initial_lump_sum=rupees(inputs.initial_lump_sum),
            expected_return_pct=pct(inputs.expected_return_pct),
            annual_step_up_pct=pct(inputs.annual_step_up_pct),
            inflation_pct=pct(inputs.inflation_pct),
            years=inputs.years,
            notes=[
                DEFAULT_RETURN_NOTE,
                "contributions at each month end; return is an effective annual rate",
                "capital-gains tax and fund expenses are not modelled",
            ],
        ),
        total_invested=rupees(final.invested),
        final_value=rupees(final.value),
        gains=rupees(final.value - final.invested),
        final_value_today_money=rupees(real_value(final.value, inputs.inflation_pct, inputs.years)),
        yearly=[
            SipPoint(year=y.year, invested=rupees(y.invested), value=rupees(y.value))
            for y in r.years
        ],
        disclaimer=DISCLAIMER,
    )


async def project_sip(ctx: ToolContext, args: SipArgs) -> SipProjection:
    return build_sip(args)


# ------------------------------------------------------------------ real cash flow


class CashFlowArgs(BaseModel):
    months: int = Field(default=6, ge=1, le=24, description="Full months to average over.")


def _shift(d: date, months: int) -> date:
    m = d.year * 12 + d.month - 1 + months
    return date(m // 12, m % 12 + 1, 1)


async def monthly_cash_flow(ctx: ToolContext, args: CashFlowArgs) -> CashFlow:
    this_month = today().replace(day=1)
    start = _shift(this_month, -args.months)
    end = date.fromordinal(this_month.toordinal() - 1)  # last day of the previous month
    async with ctx.db.session(ctx.user_id) as s:
        svc = AnalyticsService(s, ctx.user_id)
        income = await svc.spending_summary(start, end, "month", "credit")
        spend = await svc.spending_summary(start, end, "month", "debit")
    inc = {g.key[:7]: g.total for g in income.groups}
    out = {g.key[:7]: g.total for g in spend.groups}
    keys = [_shift(start, i).isoformat()[:7] for i in range(args.months)]
    rows = [
        CashFlowMonth(
            month=k,
            income=inc.get(k, Decimal(0)),
            spending=out.get(k, Decimal(0)),
            surplus=inc.get(k, Decimal(0)) - out.get(k, Decimal(0)),
        )
        for k in keys
    ]
    if not any(r.income or r.spending for r in rows):
        raise ToolError("no_transactions", "no transactions in that period", hint="ask the user")
    n = Decimal(len(rows))

    def avg(values: list[Decimal]) -> Decimal:
        return Decimal(round(sum(values, Decimal(0)) / n))

    return CashFlow(
        months=rows,
        average_income=avg([r.income for r in rows]),
        average_spending=avg([r.spending for r in rows]),
        average_surplus=avg([r.surplus for r in rows]),
        note="spending includes existing SIPs and EMIs; transfers between own accounts excluded",
    )


SIM_TOOLS: list[Tool] = [
    Tool(
        "simulate_prepay_vs_invest",
        "What-if: use a lump sum to prepay a loan, or invest it instead? Returns net worth for "
        "both options year by year, interest saved, months saved and the breakeven return. Needs "
        "the loan's outstanding amount, rate and years left.",
        PrepayArgs,
        simulate_prepay_vs_invest,
        tags=frozenset({"simulation"}),
    ),
    Tool(
        "project_sip",
        "What-if: project a monthly SIP and/or lump sum over some years at an assumed return, with "
        "optional yearly step-up; returns invested amount, value and gains by year.",
        SipArgs,
        project_sip,
        tags=frozenset({"simulation"}),
    ),
    Tool(
        "monthly_cash_flow",
        "The user's real income, spending and surplus for each of the last full months, and the "
        "averages. Use it to size a what-if on what the user can actually afford.",
        CashFlowArgs,
        monthly_cash_flow,
        tags=frozenset({"simulation", "analytics"}),
    ),
]
