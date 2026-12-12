"""Goal planner tools (ADR-0022). Headlines are written in code so a small model quotes the
figures exactly; every figure is an illustration under the stated assumptions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.core.clock import today
from app.core.money import format_inr
from app.schemas.goal_plan import GoalPlanner, GoalPlanOut, SipCalcIn, SipCalcOut
from app.services.goal_planner import GoalPlannerService, calculate
from app.tools.base import Tool, ToolContext


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def month(d: date) -> str:
    return d.strftime("%b %Y")


def goal_line(p: GoalPlanOut) -> str:
    if p.status == "reached":
        return f"{p.name}: already funded ({inr(p.corpus)} set aside)."
    if p.status == "no_date" or p.target_date is None:
        return (
            f"{p.name}: no target date; {inr(p.corpus)} set aside of {inr(p.target_amount)} "
            f"({p.funded_pct}%)."
        )
    if p.status == "overdue":
        return f"{p.name}: the target date has passed with {inr(p.corpus)} set aside."
    by = month(p.target_date)
    if p.status == "on_track":
        return (
            f"{p.name}: on track, {inr(p.projected)} projected by {by} against "
            f"{inr(p.target_future)} needed, with {inr(p.monthly_sip)} a month going in."
        )
    label = "close to target" if p.status == "close" else "behind"
    return (
        f"{p.name}: {label}, needs {inr(p.required_sip or 0)} a month to reach "
        f"{inr(p.target_future)} by {by}; {inr(p.monthly_sip)} a month goes in now, "
        f"{inr(p.extra_sip or 0)} short."
    )


def status_headline(g: GoalPlanner) -> str:
    if not g.goals:
        return "No savings goals are set up yet."
    counts: dict[str, int] = {}
    for p in g.goals:
        counts[p.status] = counts.get(p.status, 0) + 1
    names = {
        "on_track": "on track",
        "close": "close",
        "behind": "behind",
        "reached": "funded",
        "overdue": "past their date",
        "no_date": "without a date",
    }
    tally = ", ".join(f"{n} {names[s]}" for s, n in counts.items())
    head = f"{len(g.goals)} goal(s): {tally}."
    if g.total_required_sip:
        head += (
            f" Together they need {inr(g.total_required_sip)} a month against "
            f"{inr(g.total_current_sip)} going in now"
            + (
                f"; the goals that are short need {inr(g.total_extra_sip)} a month more in all."
                if g.total_extra_sip
                else "."
            )
        )
    return " ".join([head, *(goal_line(p) for p in g.goals)])


def calc_headline(c: SipCalcOut) -> str:
    years = f"{c.months // 12} years" if c.months % 12 == 0 else f"{c.months} months"
    step = (
        f", raised {c.step_up_pct}% every year ({inr(c.last_year_sip)} a month in the final "
        f"year; {inr(c.required_sip_no_step_up)} a month without the step-up)"
        if c.step_up_pct
        else ""
    )
    saved = f" on top of {inr(c.current_savings)} already saved" if c.current_savings else ""
    return (
        f"To reach {inr(c.target_today)} in today's money in {years} "
        f"({inr(c.target_future)} at {c.inflation_pct}% inflation){saved}, invest "
        f"{inr(c.required_sip)} a month{step}, assuming {c.expected_return_pct}% a year."
    )


class StatusArgs(BaseModel):
    pass


class StatusView(BaseModel):
    headline: str
    goals: list[dict[str, Any]]
    total_required_sip: Decimal
    total_current_sip: Decimal
    total_extra_sip: Decimal
    unlinked_sips: list[dict[str, Any]]
    notes: list[str]


async def goal_plan_status(ctx: ToolContext, args: StatusArgs) -> StatusView:
    async with ctx.db.session(ctx.user_id) as s:
        g = await GoalPlannerService(s, ctx.user_id).overview()
    return StatusView(
        headline=status_headline(g),
        goals=[
            p.model_dump(mode="json", exclude={"id", "linked_funds"})
            | {"linked_funds": [f.scheme_name for f in p.linked_funds]}
            for p in g.goals
        ],
        total_required_sip=g.total_required_sip,
        total_current_sip=g.total_current_sip,
        total_extra_sip=g.total_extra_sip,
        unlinked_sips=[u.model_dump(mode="json") for u in g.unlinked_sips],
        notes=g.notes,
    )


class CalcView(SipCalcOut):
    headline: str


async def required_sip(ctx: ToolContext, args: SipCalcIn) -> CalcView:
    c = calculate(args, today())
    return CalcView(headline=calc_headline(c), **c.model_dump())


GOAL_TOOLS: list[Tool] = [
    Tool(
        "goal_plan_status",
        "The user's savings goals: for each, the target grown with inflation, money set aside "
        "(saved plus linked funds), the SIP going in, the projection, the monthly SIP it needs, "
        "and whether it is on track.",
        StatusArgs,
        goal_plan_status,
        tags=frozenset({"budget"}),
    ),
    Tool(
        "required_sip",
        "Monthly SIP needed to reach an amount (in today's money) in some years or by a date, "
        "with inflation, an assumed return and an optional yearly step-up.",
        SipCalcIn,
        required_sip,
        tags=frozenset({"budget", "simulation"}),
    ),
]
