"""Emergency fund tool (ADR-0026). The headline is written in code so a small model quotes the
months covered, the target and the gap exactly."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.schemas.emergency import EmergencyOut
from app.services.emergency import EmergencyService
from app.tools.base import Tool, ToolContext
from app.tools.insurance_tools import inr


def headline(e: EmergencyOut) -> str:
    if e.status == "no_spending":
        return (
            f"Emergency fund: {inr(e.have)} you can reach within a few days, but no spending is "
            "imported yet to measure it against."
        )
    need = f"spending and EMIs ({inr(e.monthly_need)} a month)"
    if not e.monthly_emis:
        need = f"spending ({inr(e.monthly_need)} a month)"
    head = (
        f"Emergency fund: {inr(e.have)} you can reach within a few days covers "
        f"{e.months_covered} months of {need}, against a target of {e.target_months} months "
        f"({inr(e.target)})"
    )
    if e.status == "enough":
        return f"{head}: enough, {inr(e.surplus)} above the target."
    return f"{head}: {inr(e.gap)} short."


class EmergencyArgs(BaseModel):
    """No arguments: a 3B model filled in a target the user never gave, which swapped the
    9-month default for 6. Chat uses the default; the page lets the user pick (ADR-0026)."""


class EmergencyView(BaseModel):
    headline: str
    summary: dict[str, Any]
    tiers: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    notes: list[str]


async def emergency_fund(ctx: ToolContext, args: EmergencyArgs) -> EmergencyView:
    del args
    async with ctx.db.session(ctx.user_id) as s:
        e = await EmergencyService(s, ctx.user_id).check()
    return EmergencyView(
        headline=headline(e),
        summary=e.model_dump(mode="json", exclude={"tiers", "sources", "notes"}),
        tiers=[t.model_dump(mode="json") for t in e.tiers],
        sources=[x.model_dump(mode="json") for x in e.sources],
        notes=e.notes,
    )


EMERGENCY_TOOLS: list[Tool] = [
    Tool(
        "emergency_fund",
        "Whether the emergency fund is enough: money reachable within a few days (bank, liquid "
        "and short-term debt funds, FDs) as months of spending plus loan EMIs, against a target "
        "of 6 months (9 with dependents), and the gap.",
        EmergencyArgs,
        emergency_fund,
        tags=frozenset({"budget"}),
    ),
]
