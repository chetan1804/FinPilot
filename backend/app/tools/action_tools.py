"""Write tools. Each needs user approval: the agent proposes, the user sees the preview, and only
an approved proposal is executed (ADR-0006)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.clock import today
from app.core.money import format_inr
from app.schemas.finance import BudgetCreate, GoalCreate, TransactionCreate
from app.services.analytics import month_bounds
from app.services.finance import FinanceService
from app.tools.base import ActionPreview, Tool, ToolContext, ToolError

# ---------------------------------------------------------------- create budget


class CreateBudgetArgs(BaseModel):
    category: str | None = Field(default=None, description="Category name; null = overall budget.")
    amount: Decimal = Field(gt=0, le=Decimal("100000000"))
    period: Literal["monthly", "weekly", "yearly"] = "monthly"


class ActionDone(BaseModel):
    action: str
    id: uuid.UUID
    summary: str


async def _preview_budget(ctx: ToolContext, args: CreateBudgetArgs) -> ActionPreview:
    async with ctx.db.session(ctx.user_id) as s:
        if args.category:
            await FinanceService(s, ctx.user_id).category_by_name(args.category)
    target = args.category or "overall spending"
    return ActionPreview(
        tool="create_budget",
        summary=f"Create a {args.period} budget of {format_inr(args.amount)} for {target}",
        details={
            "category": args.category or "Overall",
            "amount": str(args.amount),
            "period": args.period,
            "starts_on": month_bounds(today())[0].isoformat(),
        },
        arguments=args.model_dump(mode="json"),
    )


async def create_budget(ctx: ToolContext, args: CreateBudgetArgs) -> ActionDone:
    async with ctx.db.session(ctx.user_id) as s:
        service = FinanceService(s, ctx.user_id)
        category_id = (await service.category_by_name(args.category)).id if args.category else None
        budget = await service.create_budget(
            BudgetCreate(
                category_id=category_id,
                amount=args.amount,
                period=args.period,
                starts_on=month_bounds(today())[0],
            )
        )
    preview = await _preview_budget(ctx, args)
    return ActionDone(action="create_budget", id=budget.id, summary=preview.summary)


# ---------------------------------------------------------------- recategorize


class RecategorizeArgs(BaseModel):
    transaction_id: uuid.UUID
    category: str = Field(description="New category name (exact).")


async def _preview_recategorize(ctx: ToolContext, args: RecategorizeArgs) -> ActionPreview:
    async with ctx.db.session(ctx.user_id) as s:
        service = FinanceService(s, ctx.user_id)
        txn = await service.get_transaction(args.transaction_id)
        category = await service.category_by_name(args.category)
        old = txn.category.name if txn.category else "Uncategorized"
        if txn.category_id == category.id:
            raise ToolError("no_change", f"transaction is already in {category.name}")
        return ActionPreview(
            tool="recategorize",
            summary=f"Move '{txn.description_raw[:60]}' ({format_inr(abs(txn.amount))} on "
            f"{txn.posted_at.isoformat()}) from {old} to {category.name}",
            details={"transaction_id": str(txn.id), "from": old, "to": category.name},
            arguments=args.model_dump(mode="json"),
        )


async def recategorize(ctx: ToolContext, args: RecategorizeArgs) -> ActionDone:
    preview = await _preview_recategorize(ctx, args)
    async with ctx.db.session(ctx.user_id) as s:
        service = FinanceService(s, ctx.user_id)
        category = await service.category_by_name(args.category)
        txn = await service.recategorize(args.transaction_id, category.id)
    return ActionDone(action="recategorize", id=txn.id, summary=preview.summary)


# ---------------------------------------------------------------- add transaction


class AddTransactionArgs(BaseModel):
    posted_at: date | None = Field(default=None, description="Date; default today.")
    amount: Decimal = Field(
        description="Positive number; direction says spend or income.",
        gt=0,
        le=Decimal("100000000"),
    )
    direction: Literal["debit", "credit"] = Field(
        default="debit", description="'debit' = spent, 'credit' = received"
    )
    description: str = Field(min_length=1, max_length=300)
    category: str | None = None
    account: str | None = Field(default=None, description="Account name; default the first one.")


async def _resolve_txn(ctx: ToolContext, args: AddTransactionArgs) -> tuple[TransactionCreate, str]:
    async with ctx.db.session(ctx.user_id) as s:
        service = FinanceService(s, ctx.user_id)
        accounts = await service.list_accounts()
        if not accounts:
            raise ToolError("no_accounts", "the user has no accounts yet")
        account = accounts[0]
        if args.account:
            matches = [a for a in accounts if a.name.lower() == args.account.lower()]
            if not matches:
                names = ", ".join(a.name for a in accounts)
                raise ToolError(
                    "not_found", f"unknown account {args.account!r}", hint=f"accounts: {names}"
                )
            account = matches[0]
        category_id = (await service.category_by_name(args.category)).id if args.category else None
    amount = args.amount if args.direction == "credit" else -args.amount
    data = TransactionCreate(
        account_id=account.id,
        posted_at=args.posted_at or today(),
        amount=amount,
        description=args.description,
        category_id=category_id,
    )
    return data, account.name


async def _preview_add(ctx: ToolContext, args: AddTransactionArgs) -> ActionPreview:
    data, account = await _resolve_txn(ctx, args)
    verb = "spent" if args.direction == "debit" else "received"
    return ActionPreview(
        tool="add_transaction",
        summary=f"Add '{args.description}': {format_inr(args.amount)} {verb} on "
        f"{data.posted_at.isoformat()} ({account}{', ' + args.category if args.category else ''})",
        details={
            "account": account,
            "posted_at": data.posted_at.isoformat(),
            "amount": str(data.amount),
            "category": args.category,
        },
        arguments=args.model_dump(mode="json"),
    )


async def add_transaction(ctx: ToolContext, args: AddTransactionArgs) -> ActionDone:
    preview = await _preview_add(ctx, args)
    data, _ = await _resolve_txn(ctx, args)
    async with ctx.db.session(ctx.user_id) as s:
        txn = await FinanceService(s, ctx.user_id).add_transaction(data)
    return ActionDone(action="add_transaction", id=txn.id, summary=preview.summary)


# ---------------------------------------------------------------- goals


class SetGoalArgs(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Decimal = Field(gt=0, le=Decimal("1000000000"))
    saved_amount: Decimal = Field(default=Decimal(0), ge=0)
    target_date: date | None = None


async def _preview_goal(ctx: ToolContext, args: SetGoalArgs) -> ActionPreview:
    if args.target_date is not None and args.target_date <= today():
        raise ToolError("invalid_arguments", "target_date must be in the future")
    by = f" by {args.target_date.isoformat()}" if args.target_date else ""
    return ActionPreview(
        tool="set_goal",
        summary=f"Create goal '{args.name}': save {format_inr(args.target_amount)}{by}",
        details=args.model_dump(mode="json"),
        arguments=args.model_dump(mode="json"),
    )


async def set_goal(ctx: ToolContext, args: SetGoalArgs) -> ActionDone:
    preview = await _preview_goal(ctx, args)
    async with ctx.db.session(ctx.user_id) as s:
        goal = await FinanceService(s, ctx.user_id).create_goal(
            GoalCreate(
                name=args.name,
                target_amount=args.target_amount,
                saved_amount=args.saved_amount,
                target_date=args.target_date,
            )
        )
    return ActionDone(action="set_goal", id=goal.id, summary=preview.summary)


ACTION_TOOLS: list[Tool] = [
    Tool(
        "create_budget",
        "Propose a new budget (needs user approval).",
        CreateBudgetArgs,
        create_budget,
        requires_approval=True,
        preview=_preview_budget,
        tags=frozenset({"budget", "actions"}),
    ),
    Tool(
        "recategorize",
        "Propose moving a transaction to another category (needs approval).",
        RecategorizeArgs,
        recategorize,
        requires_approval=True,
        preview=_preview_recategorize,
        tags=frozenset({"actions"}),
    ),
    Tool(
        "add_transaction",
        "Propose adding a manual transaction (needs approval).",
        AddTransactionArgs,
        add_transaction,
        requires_approval=True,
        preview=_preview_add,
        tags=frozenset({"actions"}),
    ),
    Tool(
        "set_goal",
        "Propose a savings goal (needs approval).",
        SetGoalArgs,
        set_goal,
        requires_approval=True,
        preview=_preview_goal,
        tags=frozenset({"budget", "actions"}),
    ),
]
