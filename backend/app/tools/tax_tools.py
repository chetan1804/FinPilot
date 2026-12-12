"""Capital gains and tax-harvesting tools (ADR-0018): tax arithmetic on the user's fund sales and
holdings. They report what a sale costs or saves in tax; they never say whether to sell."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.portfolio import HarvestPlan
from app.services.tax import TaxService
from app.tools.base import Tool, ToolContext, ToolError
from app.tools.portfolio_tools import NO_HOLDINGS_HINT

MAX_ROWS = 15


class GainsArgs(BaseModel):
    fy: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}$",
        description='Only if the user wrote a year, like "2025-26". Omit otherwise.',
    )
    slab_rate_pct: float | None = Field(
        default=None, ge=0, le=45, description="The user's income-tax slab rate, if they gave it."
    )


class GainsView(BaseModel):
    summary: dict[str, Any]
    taxable: list[dict[str, Any]]
    sales: list[dict[str, Any]]
    notes: list[str]


async def capital_gains(ctx: ToolContext, args: GainsArgs) -> GainsView:
    async with ctx.db.session(ctx.user_id) as s:
        r = await TaxService(s, ctx.user_id).capital_gains(args.fy, args.slab_rate_pct)
    return GainsView(
        summary=r.model_dump(include={
            "fy", "slab_rate_pct", "stcg_equity", "ltcg_equity", "stcg_slab", "ltcg_other",
            "st_losses", "lt_losses", "ltcg_exemption", "exemption_used", "exemption_left",
            "estimated_tax", "available_years",
        }) | {"sales_count": len(r.realised)},
        taxable=[b.model_dump() for b in r.taxable],
        sales=[s.model_dump(exclude={"isin"}) for s in r.realised[:MAX_ROWS]],
        notes=r.notes,
    )  # fmt: skip


class HarvestArgs(BaseModel):
    pass


class HarvestView(BaseModel):
    headline: str = Field(description="The answer in one or two sentences, written in code.")
    summary: dict[str, Any]
    steps: list[dict[str, Any]]
    funds: list[dict[str, Any]]
    notes: list[str]


async def tax_harvest(ctx: ToolContext, args: HarvestArgs) -> HarvestView:
    async with ctx.db.session(ctx.user_id) as s:
        p = await TaxService(s, ctx.user_id).harvest()
    if not p.unrealised:
        raise ToolError("no_holdings", "no mutual fund holdings imported", hint=NO_HOLDINGS_HINT)
    return HarvestView(
        headline=_headline(p),
        summary=p.model_dump(include={
            "fy", "as_of", "ltcg_exemption", "realised_ltcg", "room", "total_gain", "tax_avoided",
        }) | {"steps_count": len(p.steps), "room_left_after_steps": p.room - p.total_gain},
        steps=[s.model_dump(exclude={"isin"}) for s in p.steps],
        funds=[f.model_dump(exclude={"isin"}) for f in p.unrealised[:MAX_ROWS]],
        notes=p.notes,
    )  # fmt: skip


def _inr(v: Decimal) -> str:
    """Indian digit grouping: 1,25,000."""
    n = int(v)
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = f"{head[-2:]},{tail}"
        head = head[:-2]
    out = f"{head},{tail}" if head else tail
    return f"₹{'-' if n < 0 else ''}{out}"


def _headline(p: HarvestPlan) -> str:
    if p.room <= 0:
        return (
            f"This year's {_inr(p.ltcg_exemption)} LTCG exemption is already used: "
            f"{_inr(p.realised_ltcg)} of long-term equity gain is booked in FY {p.fy}."
        )
    if not p.steps:
        return (
            f"{_inr(p.room)} of the LTCG exemption is unused in FY {p.fy}, but no fund has "
            "long-term equity gains to book right now."
        )
    funds = "1 fund" if len(p.steps) == 1 else f"{len(p.steps)} funds"
    text = (
        f"You can book {_inr(p.total_gain)} of long-term gain tax-free in FY {p.fy} by selling "
        f"units from {funds}; booked later with no exemption left, that gain would cost about "
        f"{_inr(p.tax_avoided)} in tax."
    )
    left = p.room - p.total_gain
    if left > 0:
        text += f" {_inr(left)} of the {_inr(p.room)} exemption left stays unused."
    return text


TAX_TOOLS: list[Tool] = [
    Tool(
        "capital_gains",
        "Gains already realised on the user's past mutual fund sales in a financial year: short- "
        "and long-term gains by fund type, losses, the LTCG exemption used and an estimated tax. "
        "Not for what can still be harvested (use tax_harvest).",
        GainsArgs,
        capital_gains,
        tags=frozenset({"portfolio", "tax"}),
    ),
    Tool(
        "tax_harvest",
        "Tax harvesting: how much long-term equity gain the user can still book tax-free this "
        "year, which units would book it, and gains held per fund (long vs short term, when "
        "more units turn long term).",
        HarvestArgs,
        tax_harvest,
        tags=frozenset({"portfolio", "tax"}),
    ),
]
