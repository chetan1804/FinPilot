"""Insurance check tool (ADR-0025). The headline is written in code so a small model quotes
the cover, the need and the gap exactly. Facts about cover, never a product to buy."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.core.money import format_inr
from app.schemas.insurance import InsuranceOut
from app.services.insurance import InsuranceService
from app.tools.base import Tool, ToolContext

LIFE_STATUS = {"covered": "enough", "close": "close", "short": "short", "none": "none"}


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def life_sentence(c: InsuranceOut) -> str:
    life = c.life
    if life.status == "not_needed":
        return (
            "Life cover: no one is recorded as relying on your income and there are no loans, "
            f"so it isn't needed now (you have {inr(life.have)})."
        )
    if life.status == "no_income":
        return "Life cover: add your annual income to check it."
    p = c.profile.income_multiple if c.profile else 10
    sums = f"{p} years of income at {inr(c.income or 0)}"
    if life.loans:
        sums += f", plus loans {inr(life.loans)}"
    if life.savings:
        sums += f", less savings {inr(life.savings)}"
    if life.status == "none":
        return f"Life cover: none yet, while about {inr(life.need)} is needed ({sums})."
    head = f"Life cover: {inr(life.have)} against about {inr(life.need)} needed ({sums})"
    if life.status == "covered":
        return f"{head}: enough."
    return (
        f"{head}: {LIFE_STATUS[life.status]}. It covers {life.share_pct}% of the need; "
        f"{inr(life.gap)} more cover would close the gap."
    )


def health_sentence(c: InsuranceOut) -> str:
    h = c.health
    total = h.personal + h.employer
    parts = []
    if h.personal:
        parts.append(f"{inr(h.personal)} personal")
    if h.employer:
        parts.append(f"{inr(h.employer)} through your employer")
    have = " and ".join(parts) if parts else "none"
    s = f"Health cover: {have} against a {inr(h.target)} target"
    if h.status == "none":
        return f"{s}: none yet."
    if h.status == "short":
        s += f": {inr(h.gap)} short"
        return s + (", and the employer part ends with the job." if h.employer else ".")
    if h.status == "employer_only":
        return f"{s} ({inr(total)}): enough, but all of it ends when you leave the job."
    return f"{s}: enough."


def headline(c: InsuranceOut) -> str:
    parts = [life_sentence(c), health_sentence(c)]
    if c.yearly_premiums:
        share = f" ({c.premiums_pct_income}% of income)" if c.premiums_pct_income else ""
        parts.append(f"Premiums: {inr(c.yearly_premiums)} a year{share}.")
    if c.suggestions:
        found = "; ".join(
            f"{s.name} {inr(s.premium)} (paid {s.last_paid:%d %b %Y})" for s in c.suggestions[:3]
        )
        parts.append(
            "Already paid from your bank but not added as a policy, so their cover isn't "
            f"counted: {found}."
        )
    return " ".join(parts)


class InsuranceArgs(BaseModel):
    pass


class InsuranceView(BaseModel):
    headline: str
    life: dict[str, Any]
    health: dict[str, Any]
    summary: dict[str, Any]
    policies: list[dict[str, Any]]
    suggestions: list[dict[str, Any]]
    notes: list[str]


async def insurance_check(ctx: ToolContext, args: InsuranceArgs) -> InsuranceView:
    del args
    async with ctx.db.session(ctx.user_id) as s:
        c = await InsuranceService(s, ctx.user_id).check()
    return InsuranceView(
        headline=headline(c),
        life=c.life.model_dump(mode="json"),
        health=c.health.model_dump(mode="json"),
        summary=c.model_dump(
            mode="json",
            include={
                "as_of",
                "income",
                "income_source",
                "yearly_premiums",
                "premiums_pct_income",
                "profile",
            },
        ),
        policies=[p.model_dump(mode="json") for p in c.policies],
        suggestions=[x.model_dump(mode="json") for x in c.suggestions],
        notes=c.notes,
    )


INSURANCE_TOOLS: list[Tool] = [
    Tool(
        "insurance_check",
        "Whether life (term) and health insurance cover is enough: the cover held against the "
        "need (years of income plus loans less savings) and a health target, the premiums a "
        "year, and premiums seen in the bank that match no policy yet. Never names products.",
        InsuranceArgs,
        insurance_check,
        tags=frozenset({"budget"}),
    ),
]
