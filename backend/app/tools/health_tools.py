"""Portfolio health tool (ADR-0021). The headline is written in code so a small model quotes it;
the findings are facts about the user's funds, never a recommendation to buy, sell or switch."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.core.money import format_inr
from app.schemas.portfolio_health import PortfolioHealth
from app.services.portfolio_health import PortfolioHealthService, short
from app.tools.base import Tool, ToolContext


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def headline(h: PortfolioHealth) -> str:
    if not h.funds_count:
        return "No fund holdings are imported, so there is nothing to check."
    looks = [f for f in h.findings if f.severity != "good"]
    parts = [
        f"Health check of {h.funds_count} funds worth {inr(h.value)}: "
        + (f"{len(looks)} thing(s) to look at." if looks else "nothing stands out.")
    ]
    if h.weighted_ter_pct is not None and h.annual_cost is not None:
        parts.append(
            f"They cost {h.weighted_ter_pct}% a year on average, about {inr(h.annual_cost)} a year."
        )
    if h.direct_savings:
        total_10y = sum(d.horizon_difference for d in h.direct_savings)
        parts.append(
            f"{len(h.direct_savings)} regular plan(s) cost {inr(h.regular_extra_per_year)} a year "
            f"more than the same funds' direct plans, about {inr(total_10y)} over "
            f"{h.direct_savings[0].horizon_years} years at the assumed return; moving across "
            "is a redemption, so capital gains tax and any exit load apply."
        )
    if h.overlaps and h.overlaps[0].pct >= 25:
        o = h.overlaps[0]
        parts.append(f"Highest overlap: {short(o.fund_a)} and {short(o.fund_b)} at {o.pct}%.")
    if h.top_exposures:
        e = h.top_exposures[0]
        parts.append(f"Largest single stock: {short(e.holding)} at {e.pct}% of your equity funds.")
    return " ".join(parts)


class HealthArgs(BaseModel):
    pass


class HealthView(BaseModel):
    headline: str
    summary: dict[str, Any]
    findings: list[dict[str, Any]]
    direct_savings: list[dict[str, Any]]
    overlaps: list[dict[str, Any]]
    top_exposures: list[dict[str, Any]]
    notes: list[str]


async def portfolio_health(ctx: ToolContext, args: HealthArgs) -> HealthView:
    async with ctx.db.session(ctx.user_id) as s:
        h = await PortfolioHealthService(s, ctx.user_id).check()
    return HealthView(
        headline=headline(h),
        summary=h.model_dump(
            include={
                "funds_count",
                "value",
                "weighted_ter_pct",
                "annual_cost",
                "regular_extra_per_year",
                "holdings_coverage_pct",
            }
        ),
        findings=[f.model_dump() for f in h.findings],
        direct_savings=[d.model_dump() for d in h.direct_savings],
        overlaps=[o.model_dump() for o in h.overlaps[:5]],
        top_exposures=[
            e.model_dump(include={"holding", "value", "pct", "funds"}) for e in h.top_exposures[:5]
        ],
        notes=h.notes,
    )


HEALTH_TOOLS: list[Tool] = [
    Tool(
        "portfolio_health",
        "Health check of the user's mutual funds: what they cost (expense ratios), regular plans "
        "vs the same funds' direct plans, overlap between funds, and single-stock concentration.",
        HealthArgs,
        portfolio_health,
        tags=frozenset({"portfolio"}),
    ),
]
