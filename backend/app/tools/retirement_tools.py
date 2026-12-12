"""Retirement planner tool (ADR-0023). The headline is written in code so a small model quotes
the figures exactly; it is an illustration under stated assumptions, never a recommendation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.core.money import InrAmount, format_inr
from app.schemas.retirement import RetirementStatusOut
from app.services.retirement import RetirementService
from app.tools.base import Tool, ToolContext

LABELS = {
    "reached": "already covered by today's savings",
    "on_track": "on track",
    "close": "close",
    "behind": "behind",
    "retired": "already at retirement age",
}


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def num(d: Decimal) -> str:
    """5.00 -> '5', 7.10 -> '7.1'."""
    return format(d.normalize(), "f")


def headline(st: RetirementStatusOut) -> str:
    if st.status == "not_set_up":
        spent = (
            f" Your average monthly spending is {inr(st.monthly_expenses)}."
            if st.monthly_expenses
            else ""
        )
        return f"No retirement plan yet.{spent} Add your birth year on the Retirement page."
    assert st.corpus_needed is not None
    assert st.projected is not None
    parts = [
        f"Retiring at {st.retire_age} in {st.years_to_retire} years needs about "
        f"{inr(st.corpus_needed)}, to pay {inr(st.expenses_at_retirement or 0)} a month then "
        f"({inr(st.monthly_expenses or 0)} in today's money) until {st.life_expectancy}.",
        f"Counted: {inr(st.corpus_today)} saved today and {inr(st.monthly_sip)} a month going in, "
        f"projected to {inr(st.projected)} ({st.progress_pct}%): {LABELS[st.status]}."
        + (f" SIPs are assumed to rise {num(st.step_up_pct)}% a year." if st.step_up_pct else ""),
    ]
    if st.extra_sip:
        parts.append(
            f"Reaching it needs {inr(st.required_sip or 0)} a month in all, "
            f"{inr(st.extra_sip)} more than now."
        )
    if st.lasts_until_age is None:
        parts.append("At this pace the money lasts past age 100.")
    else:
        parts.append(f"At this pace the money lasts to about age {round(st.lasts_until_age)}.")
    others = [o for o in st.options if o.retire_age != st.retire_age]
    if others:
        alts = "; ".join(
            f"at {o.retire_age}, {inr(o.corpus_needed)} ({inr(o.required_sip)} a month)"
            for o in others
        )
        parts.append(f"Retiring {alts}.".replace("Retiring at", "Retiring instead at", 1))
    return " ".join(parts)


class RetirementArgs(BaseModel):
    retire_age: int | None = Field(
        default=None, ge=30, le=80, description="Try a different retirement age (not saved)."
    )
    monthly_expenses: InrAmount | None = Field(
        default=None, ge=0, description="Try different monthly living costs (not saved)."
    )


class RetirementView(BaseModel):
    headline: str
    summary: dict[str, Any]
    sources: list[dict[str, Any]]
    options: list[dict[str, Any]]
    notes: list[str]


async def retirement_status(ctx: ToolContext, args: RetirementArgs) -> RetirementView:
    async with ctx.db.session(ctx.user_id) as s:
        st = await RetirementService(s, ctx.user_id).status(
            retire_age=args.retire_age, monthly_expenses=args.monthly_expenses
        )
    return RetirementView(
        headline=headline(st),
        summary=st.model_dump(mode="json", exclude={"sources", "options", "plan", "notes"}),
        sources=[x.model_dump(mode="json") for x in st.sources],
        options=[o.model_dump(mode="json") for o in st.options],
        notes=st.notes,
    )


RETIREMENT_TOOLS: list[Tool] = [
    Tool(
        "retirement_status",
        "The user's retirement plan: corpus needed at retirement, savings counted (EPF, PPF, NPS, "
        "retirement funds and SIPs), projection, monthly SIP needed and how long the money "
        "lasts. Optionally try another retirement age or monthly expenses.",
        RetirementArgs,
        retirement_status,
        tags=frozenset({"budget"}),
    ),
]
