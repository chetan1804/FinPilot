"""Family view tool (ADR-0026): the user's own summary and those family members share with
them. Totals only; the headline is written in code so the model quotes the figures exactly."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.schemas.family import FamilyOut
from app.services.family import FamilyService
from app.tools.base import Tool, ToolContext
from app.tools.insurance_tools import inr


def headline(f: FamilyOut) -> str:
    me = next(m for m in f.members if m.is_me)
    if len(f.members) == 1:
        return (
            f"No family member shares their money with you yet, so this is yours alone: net "
            f"worth {inr(me.net_worth)}."
        )
    parts = ", ".join(f"{m.name} {inr(m.net_worth)}" for m in f.members)
    c = f.combined
    text = (
        f"Family net worth: {inr(c.net_worth)} ({parts}), with {inr(c.funds_value)} in mutual "
        f"funds and {inr(c.liabilities)} of loans"
    )
    if c.monthly_emis:
        text += f" ({inr(c.monthly_emis)} of EMIs a month)"
    return text + "."


class FamilyArgs(BaseModel):
    pass


class FamilyView(BaseModel):
    headline: str
    combined: dict[str, Any]
    members: list[dict[str, Any]]
    notes: list[str]


async def family_overview(ctx: ToolContext, args: FamilyArgs) -> FamilyView:
    del args
    async with ctx.db.session(ctx.user_id) as s:
        f = await FamilyService(ctx.db, s, ctx.user_id).overview()
    return FamilyView(
        headline=headline(f),
        combined=f.combined.model_dump(mode="json"),
        members=[m.model_dump(mode="json", exclude={"share_id"}) for m in f.members],
        notes=f.notes,
    )


FAMILY_TOOLS: list[Tool] = [
    Tool(
        "family_overview",
        "The family's combined money: the user's own net worth, funds and loans plus those of "
        "family members who share with them in NetFinMantra, and the combined totals.",
        FamilyArgs,
        family_overview,
        tags=frozenset({"budget"}),
    ),
]
