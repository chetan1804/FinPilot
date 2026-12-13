"""Tax saver tools (ADR-0019): the user's deductions, 80C progress and old vs new regime.

Read tools return a ``headline`` written in code, so a small model quotes the comparison instead
of composing it. The two write tools only propose: the user approves the change first (ADR-0006).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.core.clock import today
from app.core.money import format_inr
from app.portfolio.tax import fy_of
from app.schemas.tax import Section, TaxEntryIn, TaxProfileIn, TaxSaverStatus
from app.services.tax_saver import TaxSaverService
from app.taxes.income import LIMITS, SECTION_LABELS, Profile, compare
from app.tools.base import ActionPreview, Tool, ToolContext

MAX_ITEMS = 20


def inr(v: Decimal | float | int) -> str:
    return format_inr(Decimal(round(float(v)))).removesuffix(".00")


def headline(st: TaxSaverStatus) -> str:
    parts = [
        f"80C: {inr(st.used_80c)} of {inr(LIMITS['80C'])} used, {inr(st.left_80c)} left, "
        f"{st.days_left} days before FY {st.fy} ends."
    ]
    c = st.comparison
    if c is None:
        parts.append("No salary is known yet, so the regimes can't be compared.")
        return " ".join(parts)
    basis = "estimated from take-home credits" if st.salary_source == "estimated" else "you entered"
    parts.append(
        f"On a salary of {inr(st.salary or 0)} ({basis}), tax is {inr(c.old.tax)} under the old "
        f"regime and {inr(c.new.tax)} under the new regime."
    )
    if c.better == "same":
        parts.append("Both regimes cost the same.")
    else:
        parts.append(f"The {c.better} regime costs {inr(c.saving)} less.")
    if c.better == "new" and c.breakeven_deductions is None:
        parts.append("Even the maximum old-regime deductions wouldn't make the old regime cheaper.")
    elif c.better == "new" and c.breakeven_deductions is not None:
        parts.append(
            f"The old regime would cost the same with {inr(c.breakeven_deductions)} of deductions."
        )
    return " ".join(parts)


class StatusArgs(BaseModel):
    fy: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}$",
        description='Only if the user wrote a financial year, like "2025-26". Omit otherwise.',
    )


class StatusView(BaseModel):
    headline: str
    summary: dict[str, Any]
    sections: list[dict[str, Any]]
    items: list[dict[str, Any]]
    comparison: dict[str, Any] | None
    notes: list[str]


async def tax_saver_status(ctx: ToolContext, args: StatusArgs) -> StatusView:
    async with ctx.db.session(ctx.user_id) as s:
        st = await TaxSaverService(s, ctx.user_id).status(args.fy)
    return StatusView(
        headline=headline(st),
        summary=st.model_dump(include={
            "fy", "days_left", "salary", "salary_source", "used_80c", "left_80c", "other_income",
        }),
        sections=[x.model_dump(exclude={"label"}) for x in st.sections if x.claimed or x.left],
        items=[i.model_dump(include={"section", "label", "amount", "on", "source"})
               for i in st.items[:MAX_ITEMS]],
        comparison=st.comparison.model_dump() if st.comparison else None,
        notes=st.notes,
    )  # fmt: skip


class CompareArgs(BaseModel):
    annual_salary: Decimal = Field(gt=0, le=Decimal("100000000"),
                                   description="Gross salary for the year, in rupees.")  # fmt: skip
    extra_deductions: Decimal = Field(
        default=Decimal(0), ge=0, le=Decimal("1000000"),
        description="Old-regime deductions on top of what the user already has (e.g. a planned "
        "PPF deposit), in rupees.",
    )  # fmt: skip


class CompareView(BaseModel):
    headline: str
    assumptions: dict[str, Any]
    old_tax: Decimal
    new_tax: Decimal
    better: str
    saving: Decimal
    breakeven_deductions: Decimal | None


async def compare_regimes(ctx: ToolContext, args: CompareArgs) -> CompareView:
    """A what-if: nothing is saved."""
    async with ctx.db.session(ctx.user_id) as s:
        st = await TaxSaverService(s, ctx.user_id).status()
    claimed: dict[str, float] = {
        x.section: float(x.claimed) for x in st.sections if x.section != "80TTA"
    }
    claimed["80C"] = claimed.get("80C", 0.0) + float(args.extra_deductions)
    interest = float(st.other_income)
    c = compare(st.fy, Profile(float(args.annual_salary), interest, interest, st.parents_senior),
                claimed)  # fmt: skip
    text = (
        f"On a salary of {inr(args.annual_salary)} in FY {st.fy}, tax is {inr(c.old.tax)} under "
        f"the old regime and {inr(c.new.tax)} under the new regime"
    )
    text += (
        "; both cost the same."
        if c.better == "same"
        else (f"; the {c.better} regime costs {inr(c.saving)} less.")
    )
    return CompareView(
        headline=text,
        assumptions={
            "annual_salary": args.annual_salary,
            "old_regime_deductions": Decimal(round(sum(c.old.deductions.values()))),
            "fy": st.fy,
        },
        old_tax=Decimal(round(c.old.tax)),
        new_tax=Decimal(round(c.new.tax)),
        better=c.better,
        saving=Decimal(round(c.saving)),
        breakeven_deductions=Decimal(round(c.breakeven_deductions))
        if c.breakeven_deductions is not None
        else None,
    )


# ---------------------------------------------------------------- write tools (need approval)


class SalaryArgs(BaseModel):
    annual_salary: Decimal = Field(
        gt=0, le=Decimal("100000000"), description="Gross salary for this financial year, rupees."
    )
    parents_senior: bool = Field(default=False, description="Parents are 60 or older.")


class TaxDone(BaseModel):
    action: str
    summary: str


async def _preview_salary(ctx: ToolContext, args: SalaryArgs) -> ActionPreview:
    fy = fy_of(today())
    return ActionPreview(
        tool="set_tax_salary",
        summary=f"Save a gross salary of {inr(args.annual_salary)} for FY {fy}",
        details={
            "fy": fy,
            "annual_salary": str(args.annual_salary),
            "parents_senior": args.parents_senior,
        },
        arguments=args.model_dump(mode="json"),
    )


async def set_tax_salary(ctx: ToolContext, args: SalaryArgs) -> TaxDone:
    async with ctx.db.session(ctx.user_id) as s:
        st = await TaxSaverService(s, ctx.user_id).save_profile(
            TaxProfileIn(annual_salary=args.annual_salary, parents_senior=args.parents_senior)
        )
    return TaxDone(action="set_tax_salary", summary=headline(st))


class DeductionArgs(BaseModel):
    section: Section = Field(description="80C, 80CCD1B (own NPS), 80D_self, 80D_parents, "
                                         "80TTA or 24B (home-loan interest).")  # fmt: skip
    label: str = Field(min_length=1, max_length=160, description="What it is, e.g. 'EPF'.")
    amount: Decimal = Field(gt=0, le=Decimal("10000000"), description="Rupees paid this year.")


async def _preview_deduction(ctx: ToolContext, args: DeductionArgs) -> ActionPreview:
    fy = fy_of(today())
    return ActionPreview(
        tool="add_tax_deduction",
        summary=f"Add {inr(args.amount)} under {args.section} ({args.label}) for FY {fy}",
        details={
            "fy": fy,
            "section": SECTION_LABELS[args.section],
            "label": args.label,
            "amount": str(args.amount),
        },
        arguments=args.model_dump(mode="json"),
    )


async def add_tax_deduction(ctx: ToolContext, args: DeductionArgs) -> TaxDone:
    async with ctx.db.session(ctx.user_id) as s:
        service = TaxSaverService(s, ctx.user_id)
        await service.add_entry(TaxEntryIn(section=args.section, label=args.label,
                                           amount=args.amount))  # fmt: skip
        st = await service.status()
    return TaxDone(action="add_tax_deduction", summary=headline(st))


TAX_SAVER_TOOLS: list[Tool] = [
    Tool(
        "tax_saver_status",
        "The user's income tax this year: deductions found in their transactions and entered by "
        "them, 80C used and left, and old vs new regime on their salary.",
        StatusArgs,
        tax_saver_status,
        tags=frozenset({"tax"}),
    ),
    Tool(
        "compare_regimes",
        "What-if: old vs new regime tax for a salary the user names, with their current "
        "deductions plus any extra they plan. Saves nothing.",
        CompareArgs,
        compare_regimes,
        tags=frozenset({"tax"}),
    ),
    Tool(
        "set_tax_salary",
        "Propose saving the user's gross salary for this financial year (needs approval).",
        SalaryArgs,
        set_tax_salary,
        requires_approval=True,
        preview=_preview_salary,
        tags=frozenset({"tax", "actions"}),
    ),
    Tool(
        "add_tax_deduction",
        "Propose adding a deduction NetFinMantra can't see, like EPF or home-loan interest (needs "
        "approval).",
        DeductionArgs,
        add_tax_deduction,
        requires_approval=True,
        preview=_preview_deduction,
        tags=frozenset({"tax", "actions"}),
    ),
]
