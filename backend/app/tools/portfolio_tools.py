"""Mutual fund portfolio tools (ADR-0017): read-only views of the user's imported holdings.

Outputs are trimmed to what an answer needs, so the numeric-grounding ledger stays small.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.portfolio import PortfolioService
from app.tools.base import Tool, ToolContext, ToolError

NO_HOLDINGS_HINT = (
    "tell the user no mutual fund holdings are imported yet; they can import a CAS statement "
    "or CSV on the Portfolio page"
)


class PortfolioArgs(BaseModel):
    pass


class PortfolioView(BaseModel):
    """Summary plus the top holdings, without per-holding SIP details."""

    summary: dict[str, Any]
    holdings: list[dict[str, Any]]
    allocation_by_asset: list[dict[str, Any]]


def _holding_row(h: Any) -> dict[str, Any]:
    return {
        "scheme_name": h.scheme_name,
        "isin": h.isin,
        "asset_class": h.asset_class,
        "category": h.category,
        "current_value": h.current_value,
        "invested": h.invested,
        "unrealised_gain": h.unrealised_gain,
        "unrealised_gain_pct": h.unrealised_gain_pct,
        "xirr_pct": h.xirr_pct,
        "weight_pct": h.weight_pct,
        "nav_date": h.nav_date,
    }


async def portfolio_summary(ctx: ToolContext, args: PortfolioArgs) -> PortfolioView:
    async with ctx.db.session(ctx.user_id) as s:
        p = await PortfolioService(s, ctx.user_id).summary()
    if not p.holdings_count:
        raise ToolError("no_holdings", "no mutual fund holdings imported", hint=NO_HOLDINGS_HINT)
    return PortfolioView(
        summary={
            "as_of": p.as_of,
            "current_value": p.current_value,
            "invested": p.invested,
            "unrealised_gain": p.unrealised_gain,
            "unrealised_gain_pct": p.unrealised_gain_pct,
            "realised_gain": p.realised_gain,
            "xirr_pct": p.xirr_pct,
            "day_change": p.day_change,
            "day_change_pct": p.day_change_pct,
            "holdings_count": p.holdings_count,
            "monthly_sip_total": p.monthly_sip_total,
            "stale_navs": p.stale_navs,
            "notes": p.notes,
        },
        holdings=[_holding_row(h) for h in p.holdings[:10]],
        allocation_by_asset=[a.model_dump() for a in p.allocation_by_asset],
    )


class HoldingsArgs(BaseModel):
    sort_by: Literal["value", "gain", "gain_pct", "xirr"] = Field(
        default="value", description="Order: current value, gain in rupees, gain %, or XIRR."
    )
    order: Literal["desc", "asc"] = Field(
        default="desc", description="desc = best/biggest first; asc = worst/smallest first."
    )
    asset_class: Literal["equity", "debt", "hybrid", "gold", "other"] | None = None
    limit: int = Field(default=10, ge=1, le=30)


class HoldingsOut(BaseModel):
    sort_by: str
    order: str
    holdings: list[dict[str, Any]]
    total_holdings: int


_SORT = {
    "value": lambda h: h.current_value,
    "gain": lambda h: h.unrealised_gain,
    "gain_pct": lambda h: h.unrealised_gain_pct if h.unrealised_gain_pct is not None else -1e9,
    "xirr": lambda h: h.xirr_pct if h.xirr_pct is not None else -1e9,
}


async def list_holdings(ctx: ToolContext, args: HoldingsArgs) -> HoldingsOut:
    async with ctx.db.session(ctx.user_id) as s:
        rows = await PortfolioService(s, ctx.user_id).holdings()
    if not rows:
        raise ToolError("no_holdings", "no mutual fund holdings imported", hint=NO_HOLDINGS_HINT)
    if args.asset_class:
        rows = [h for h in rows if h.asset_class == args.asset_class]
    rows.sort(key=_SORT[args.sort_by], reverse=args.order == "desc")
    return HoldingsOut(
        sort_by=args.sort_by,
        order=args.order,
        holdings=[_holding_row(h) for h in rows[: args.limit]],
        total_holdings=len(rows),
    )


class HoldingArgs(BaseModel):
    scheme: str = Field(description="Fund name as the user said it (e.g. 'parag parikh'), or ISIN.")


class HoldingDetailOut(BaseModel):
    holding: dict[str, Any]
    sip: dict[str, Any] | None
    recent_transactions: list[dict[str, Any]]
    transactions_count: int


async def holding_details(ctx: ToolContext, args: HoldingArgs) -> HoldingDetailOut:
    async with ctx.db.session(ctx.user_id) as s:
        svc = PortfolioService(s, ctx.user_id)
        matches = await svc.find_isin(args.scheme)
        if not matches:
            raise ToolError(
                "holding_not_found",
                f"no holding matches {args.scheme!r}",
                hint="call list_holdings to see the fund names, then retry with one of them",
            )
        if len(matches) > 1:
            raise ToolError(
                "ambiguous_holding",
                "several holdings match: " + "; ".join(name for _, name in matches[:6]),
                hint="ask the user which one, or retry with a more specific name",
            )
        d = await svc.holding_detail(matches[0][0])
    h = d.holding
    row = _holding_row(h) | {
        "units": h.units,
        "nav": h.nav,
        "realised_gain": h.realised_gain,
        "day_change": h.day_change,
        "avg_holding_days": h.avg_holding_days,
        "folios": h.folios,
    }
    return HoldingDetailOut(
        holding=row,
        sip=h.sip.model_dump() if h.sip else None,
        recent_transactions=[t.model_dump() for t in d.transactions[:8]],
        transactions_count=len(d.transactions),
    )


class SipListArgs(BaseModel):
    active_only: bool = Field(default=True, description="Only SIPs with a recent instalment.")


class SipsOut(BaseModel):
    sips: list[dict[str, Any]]
    monthly_total: Decimal
    count: int


async def list_sips(ctx: ToolContext, args: SipListArgs) -> SipsOut:
    async with ctx.db.session(ctx.user_id) as s:
        p = await PortfolioService(s, ctx.user_id).summary()
    if not p.holdings_count and not p.sips:
        raise ToolError("no_holdings", "no mutual fund holdings imported", hint=NO_HOLDINGS_HINT)
    sips = [x for x in p.sips if x.active or not args.active_only]
    return SipsOut(
        sips=[x.model_dump(exclude={"isin"}) for x in sips],
        monthly_total=p.monthly_sip_total,
        count=len(sips),
    )


PORTFOLIO_TOOLS: list[Tool] = [
    Tool(
        "portfolio_summary",
        "The user's mutual fund portfolio: current value, amount invested, gain, XIRR, today's "
        "change, asset allocation and the largest holdings.",
        PortfolioArgs,
        portfolio_summary,
        tags=frozenset({"portfolio"}),
    ),
    Tool(
        "list_holdings",
        "The user's mutual fund holdings sorted by value, gain, gain % or XIRR (best or worst "
        "first), optionally only equity/debt/hybrid/gold funds.",
        HoldingsArgs,
        list_holdings,
        tags=frozenset({"portfolio"}),
    ),
    Tool(
        "holding_details",
        "One fund the user holds: units, NAV, value, cost, gains, XIRR, its SIP and recent "
        "transactions. Pass the fund name as the user wrote it.",
        HoldingArgs,
        holding_details,
        tags=frozenset({"portfolio"}),
    ),
    Tool(
        "list_sips",
        "The user's mutual fund SIPs detected from their transactions: fund, monthly amount, "
        "date, since when, and the monthly total.",
        SipListArgs,
        list_sips,
        tags=frozenset({"portfolio"}),
    ),
]
