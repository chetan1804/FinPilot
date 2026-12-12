"""Upcoming payments tool (ADR-0024). The headline is written in code so a small model quotes
the dates and amounts exactly."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.core.money import format_inr
from app.schemas.upcoming import UpcomingOut
from app.services.upcoming import UpcomingService
from app.tools.base import Tool, ToolContext


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def headline(u: UpcomingOut) -> str:
    upcoming = [i for i in u.items if i.status == "upcoming" and i.amount is not None]
    if not upcoming:
        return f"Nothing recurring is due in the next {u.days} days."
    first = f"{inr(u.due_window)} is due in the next {u.days} days across {len(upcoming)} payments"
    if u.days > 7:
        first += f", {inr(u.due_7d)} of it in the next 7 days"
    parts = [first + "."]
    if u.by_kind:
        parts.append("By type: " + ", ".join(f"{k.label} {inr(k.total)}" for k in u.by_kind) + ".")
    soon = upcoming[:3]
    parts.append(
        "Next: " + "; ".join(f"{i.name} {inr(i.amount or 0)} on {i.date:%d %b}" for i in soon) + "."
    )
    if u.bank_balance is not None and u.after_window is not None:
        left = (
            f"{inr(u.after_window)} left after these payments"
            if u.after_window >= 0
            else f"{inr(-u.after_window)} short of these payments"
        )
        parts.append(f"Bank balance {inr(u.bank_balance)}, {left} (income not counted).")
        if u.low_balance:
            parts.append("The balance is below what is due in the next 7 days.")
    if u.not_imported_total:
        parts.append(
            f"{inr(u.not_imported_total)} more was expected since the last import "
            f"({u.data_through:%d %b}) and may already be paid."
        )
    taxes = [i for i in u.items if i.kind == "tax"]
    if taxes:
        dates = "; ".join(f"{t.name} on {t.date:%d %b}" for t in taxes)
        parts.append(f"Tax dates, with no amount (it depends on your tax): {dates}.")
    return " ".join(parts)


class UpcomingArgs(BaseModel):
    days: int = Field(default=30, ge=7, le=120, description="How many days ahead to look.")


class UpcomingView(BaseModel):
    headline: str
    summary: dict[str, Any]
    items: list[dict[str, Any]]
    by_kind: list[dict[str, Any]]
    notes: list[str]


async def upcoming_payments(ctx: ToolContext, args: UpcomingArgs) -> UpcomingView:
    async with ctx.db.session(ctx.user_id) as s:
        u = await UpcomingService(s, ctx.user_id).upcoming(args.days)
    return UpcomingView(
        headline=headline(u),
        summary=u.model_dump(
            mode="json",
            include={
                "as_of",
                "days",
                "data_through",
                "due_7d",
                "due_window",
                "not_imported_total",
                "bank_balance",
                "after_window",
                "low_balance",
            },
        ),
        # only what is still to come: "not imported" dates are a total, so the model never
        # lists a payment that may already be made as due
        items=[i.model_dump(mode="json") for i in u.items if i.status == "upcoming"][:40],
        by_kind=[k.model_dump(mode="json") for k in u.by_kind],
        notes=u.notes,
    )


UPCOMING_TOOLS: list[Tool] = [
    Tool(
        "upcoming_payments",
        "Payments coming up in the next days: SIPs, loan EMIs, rent and bills, subscriptions and "
        "tax dates, with totals for the next 7 days and the window, and the bank balance left.",
        UpcomingArgs,
        upcoming_payments,
        tags=frozenset({"analytics"}),
    ),
]
