"""Net worth tools (ADR-0020). The read tool returns a ``headline`` written in code so a small
model quotes the figures; adding an asset or loan only proposes (ADR-0006)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.clock import today
from app.core.money import format_inr
from app.networth.valuation import ASSET_KINDS, LIABILITY_KINDS
from app.schemas.networth import NetWorthItemIn, NetWorthStatus
from app.services.networth import NetWorthService
from app.tools.base import ActionPreview, Tool, ToolContext

KINDS = (*ASSET_KINDS, *LIABILITY_KINDS)


def inr(v: Decimal | float | int) -> str:
    text = format_inr(Decimal(round(abs(float(v))))).removesuffix(".00")
    return f"-{text}" if float(v) < 0 else text


def headline(st: NetWorthStatus) -> str:
    if not st.lines:
        return "No assets or loans are recorded yet, so net worth can't be worked out."
    parts = [
        f"Net worth: {inr(st.net_worth)} ({inr(st.assets)} of assets minus "
        f"{inr(st.liabilities)} of liabilities) as of {st.as_of.isoformat()}."
    ]
    if st.change_12m is not None:
        direction = "Up" if st.change_12m >= 0 else "Down"
        pct = f" ({abs(st.change_12m_pct)}%)" if st.change_12m_pct is not None else ""
        parts.append(f"{direction} {inr(abs(st.change_12m))}{pct} in the last 12 months.")
    if st.allocation:
        top = st.allocation[0]
        parts.append(f"Largest share: {top.label} at {top.pct}% of assets.")
    loans = [ln for ln in st.lines if ln.side == "liability"]
    if loans:
        big = max(loans, key=lambda ln: ln.value)
        left = f", {big.months_left} EMIs left" if big.months_left else ""
        parts.append(f"Biggest loan: {big.name} with {inr(big.value)} outstanding{left}.")
    return " ".join(parts)


class StatusArgs(BaseModel):
    pass


class StatusView(BaseModel):
    headline: str
    summary: dict[str, Any]
    lines: list[dict[str, Any]]
    allocation: list[dict[str, Any]]
    trend: list[dict[str, Any]]
    notes: list[str]


async def net_worth_status(ctx: ToolContext, args: StatusArgs) -> StatusView:
    async with ctx.db.session(ctx.user_id) as s:
        st = await NetWorthService(s, ctx.user_id).status()
    return StatusView(
        headline=headline(st),
        summary=st.model_dump(include={
            "as_of", "net_worth", "assets", "liabilities", "mutual_funds", "change_12m",
            "change_12m_pct", "debt_to_assets_pct", "monthly_emi",
        }),
        lines=[ln.model_dump(include={"side", "kind_label", "name", "value", "months_left"})
               for ln in st.lines],
        allocation=[a.model_dump(include={"label", "value", "pct"}) for a in st.allocation],
        trend=[t.model_dump() for t in st.trend[-12:]],
        notes=st.notes,
    )  # fmt: skip


class ItemArgs(BaseModel):
    kind: Literal[
        "bank", "fd", "ppf", "epf", "nps", "stocks", "gold", "property", "other_asset",
        "home_loan", "car_loan", "personal_loan", "education_loan", "credit_card", "other_loan",
    ] = Field(description="What it is. Loans and credit card dues are liabilities.")  # fmt: skip
    name: str = Field(min_length=1, max_length=120, description="e.g. 'SBI FD' or 'Home loan'.")
    amount: Decimal = Field(ge=0, le=Decimal("1e12"), description="Value or amount owed today.")
    rate_pct: Decimal | None = Field(
        default=None, ge=0, le=50, description="Interest rate % a year, if the user gave one."
    )
    emi: Decimal | None = Field(default=None, gt=0, description="Monthly EMI, for loans only.")


class NetWorthDone(BaseModel):
    action: str
    summary: str


def _body(args: ItemArgs) -> NetWorthItemIn:
    side: Literal["asset", "liability"] = "asset" if args.kind in ASSET_KINDS else "liability"
    emi = args.emi if side == "liability" else None
    return NetWorthItemIn(side=side, kind=args.kind, name=args.name, amount=args.amount,
                          rate_pct=args.rate_pct, emi=emi)  # fmt: skip


async def _preview_item(ctx: ToolContext, args: ItemArgs) -> ActionPreview:
    body = _body(args)
    label = ASSET_KINDS[args.kind][0] if body.side == "asset" else LIABILITY_KINDS[args.kind]
    what = "an asset" if body.side == "asset" else "a liability"
    details: dict[str, Any] = {"kind": label, "name": args.name, "amount": str(args.amount),
                               "as_of": today().isoformat()}  # fmt: skip
    if args.rate_pct is not None:
        details["rate_pct"] = str(args.rate_pct)
    if body.emi is not None:
        details["emi"] = str(body.emi)
    return ActionPreview(
        tool="add_net_worth_item",
        summary=f"Add {what}: {args.name} ({label}), {inr(args.amount)}",
        details=details,
        arguments=args.model_dump(mode="json"),
    )


async def add_net_worth_item(ctx: ToolContext, args: ItemArgs) -> NetWorthDone:
    async with ctx.db.session(ctx.user_id) as s:
        service = NetWorthService(s, ctx.user_id)
        await service.add(_body(args))
        st = await service.status()
    return NetWorthDone(action="add_net_worth_item", summary=headline(st))


NETWORTH_TOOLS: list[Tool] = [
    Tool(
        "net_worth_status",
        "The user's net worth: assets (mutual funds, bank, FD, PPF, EPF, gold, property...) minus "
        "loans, by asset class, its 12-month change and trend, and loan EMIs left.",
        StatusArgs,
        net_worth_status,
        tags=frozenset({"portfolio"}),
    ),
    Tool(
        "add_net_worth_item",
        "Propose recording an asset or a loan the user tells you about (needs approval).",
        ItemArgs,
        add_net_worth_item,
        requires_approval=True,
        preview=_preview_item,
        tags=frozenset({"portfolio", "actions"}),
    ),
]
