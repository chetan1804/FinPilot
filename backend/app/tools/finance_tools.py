"""Read-only finance tools. Each wraps a service and returns its typed output unchanged, so every
number the agent states can be traced to a tool result (numeric grounding, ADR-0007)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError
from app.schemas.analytics import (
    AnomalyReport,
    BudgetStatus,
    ForecastOut,
    GroupBy,
    MonthExplanation,
    PeriodComparison,
    SpendingSummary,
    SubscriptionReport,
    TxnBrief,
)
from app.schemas.finance import TransactionFilter
from app.services.analytics import AnalyticsService
from app.services.finance import FinanceService
from app.services.insights import InsightsService
from app.tools.base import Tool, ToolContext, ToolError
from app.tools.periods import PeriodSpec, parse_month, resolve_period

# ---------------------------------------------------------------- spending summary


class SpendingSummaryArgs(BaseModel):
    period: PeriodSpec = "this_month"
    group_by: GroupBy = "category"
    direction: Literal["debit", "credit"] = Field(
        default="debit", description="'debit' = spending, 'credit' = income/refunds."
    )
    category: str | None = Field(default=None, description="Only this category (exact name).")
    merchant: str | None = Field(default=None, description="Only merchants matching this text.")
    top_n: int = Field(default=10, ge=1, le=50)


async def _category(s: AsyncSession, user_id: uuid.UUID, name: str | None) -> str | None:
    """Canonical category name ("food and dining" -> "Food & Dining")."""
    if not name or name.lower() == "uncategorized":
        return name
    return (await FinanceService(s, user_id).category_by_name(name)).name


async def _category_or_merchant(
    s: AsyncSession, user_id: uuid.UUID, category: str | None, merchant: str | None
) -> tuple[str | None, str | None]:
    """Resolve the category; a merchant passed as the category becomes the merchant filter.

    Models often send ``category="Zomato"``. When that is no category but matches the user's
    merchants (and no merchant filter was given), filter by merchant instead of failing; the
    result's ``filters`` shows what was applied.
    """
    try:
        return await _category(s, user_id, category), merchant
    except NotFoundError:
        if not category or merchant or not await FinanceService(s, user_id).has_merchant(category):
            raise
        return None, category.strip()


async def get_spending_summary(ctx: ToolContext, args: SpendingSummaryArgs) -> SpendingSummary:
    start, end = resolve_period(args.period, today())
    async with ctx.db.session(ctx.user_id) as s:
        category, merchant = await _category_or_merchant(
            s, ctx.user_id, args.category, args.merchant
        )
        return await AnalyticsService(s, ctx.user_id).spending_summary(
            start, end, args.group_by, args.direction, category, merchant, args.top_n
        )


# ---------------------------------------------------------------- compare periods


class ComparePeriodsArgs(BaseModel):
    period_a: PeriodSpec = Field(
        description="Reference period, usually the earlier one (e.g. 2026-09)."
    )
    period_b: PeriodSpec = Field(
        description="Period compared against A (e.g. 2026-10); deltas are B - A."
    )
    group_by: GroupBy = "category"
    category: str | None = None
    merchant: str | None = None
    top_n: int = Field(default=12, ge=1, le=50)


async def compare_periods(ctx: ToolContext, args: ComparePeriodsArgs) -> PeriodComparison:
    now = today()
    a_start, a_end = resolve_period(args.period_a, now)
    b_start, b_end = resolve_period(args.period_b, now)
    async with ctx.db.session(ctx.user_id) as s:
        category, merchant = await _category_or_merchant(
            s, ctx.user_id, args.category, args.merchant
        )
        return await AnalyticsService(s, ctx.user_id).compare_periods(
            a_start, a_end, b_start, b_end, args.group_by, category, merchant, args.top_n
        )


# ---------------------------------------------------------------- explain month


class ExplainMonthArgs(BaseModel):
    month: str | None = Field(default=None, description="YYYY-MM; default the current month.")
    baseline_months: int = Field(default=3, ge=1, le=12)


async def explain_month(ctx: ToolContext, args: ExplainMonthArgs) -> MonthExplanation:
    month = parse_month(args.month, today())
    async with ctx.db.session(ctx.user_id) as s:
        return await AnalyticsService(s, ctx.user_id).explain_month(month, args.baseline_months)


# ---------------------------------------------------------------- list transactions


class ListTransactionsArgs(BaseModel):
    period: PeriodSpec = "last_3_months"
    category: str | None = Field(default=None, description="Exact category name.")
    merchant: str | None = None
    search: str | None = Field(default=None, description="Free text over the bank narration.")
    direction: Literal["debit", "credit"] | None = None
    min_amount: Decimal | None = Field(default=None, ge=0, description="Absolute amount floor.")
    max_amount: Decimal | None = Field(default=None, ge=0)
    sort: Literal["recent", "largest"] = "recent"
    limit: int = Field(default=20, ge=1, le=50)


class TransactionList(BaseModel):
    period_start: date
    period_end: date
    total_matching: int
    returned: int
    transactions: list[TxnBrief]


async def list_transactions(ctx: ToolContext, args: ListTransactionsArgs) -> TransactionList:
    start, end = resolve_period(args.period, today())
    async with ctx.db.session(ctx.user_id) as s:
        service = FinanceService(s, ctx.user_id)
        category_id: uuid.UUID | None = None
        category_name: str | None = None
        if args.category:
            category = await service.category_by_name(args.category)
            category_id, category_name = category.id, category.name
        if (
            args.sort == "largest"
            and args.direction in (None, "debit")
            and not (args.merchant or args.search or args.min_amount or args.max_amount)
        ):
            briefs = await AnalyticsService(s, ctx.user_id).largest_transactions(
                start, end, args.limit, category_name
            )
            return TransactionList(
                period_start=start,
                period_end=end,
                total_matching=len(briefs),
                returned=len(briefs),
                transactions=briefs,
            )
        rows, total = await service.search_transactions(
            TransactionFilter(
                date_from=start,
                date_to=end,
                category_id=category_id,
                merchant=args.merchant,
                search=args.search,
                direction=args.direction,
                min_amount=args.min_amount,
                max_amount=args.max_amount,
                limit=200 if args.sort == "largest" else args.limit,
            )
        )
        if args.sort == "largest":
            rows = sorted(rows, key=lambda t: abs(t.amount), reverse=True)
        briefs = [
            TxnBrief(
                id=t.id,
                posted_at=t.posted_at,
                amount=t.amount,
                merchant=t.merchant_norm,
                description=t.description_raw,
                category=t.category.name if t.category else None,
            )
            for t in rows[: args.limit]
        ]
        return TransactionList(
            period_start=start,
            period_end=end,
            total_matching=total,
            returned=len(briefs),
            transactions=briefs,
        )


# ---------------------------------------------------------------- insights


class SubscriptionsArgs(BaseModel):
    include_inactive: bool = Field(default=False, description="Include cancelled/stopped ones.")


async def find_subscriptions(ctx: ToolContext, args: SubscriptionsArgs) -> SubscriptionReport:
    async with ctx.db.session(ctx.user_id) as s:
        return await InsightsService(s, ctx.user_id).subscriptions(today(), args.include_inactive)


AnomalyKind = Literal["duplicate", "unusual_amount", "unusual_merchant_amount", "outlier_pattern"]


class AnomaliesArgs(BaseModel):
    lookback_days: int = Field(default=365, ge=7, le=400, description="How far back to look.")
    kinds: list[AnomalyKind] | None = Field(
        default=None,
        description="Only these kinds; e.g. ['duplicate'] for 'was I charged twice'. Null = all.",
    )


async def detect_anomalies(ctx: ToolContext, args: AnomaliesArgs) -> AnomalyReport:
    now = today()
    async with ctx.db.session(ctx.user_id) as s:
        report = await InsightsService(s, ctx.user_id).anomalies(
            now, since=now - timedelta(days=args.lookback_days)
        )
    found = [a for a in report.anomalies if not args.kinds or a.kind in args.kinds]
    # duplicates first (money the user can get back), then newest first within each group
    found.sort(key=lambda a: (a.kind != "duplicate", -a.posted_at.toordinal()))
    return report.model_copy(update={"anomalies": found})


class ForecastArgs(BaseModel):
    category: str | None = Field(default=None, description="Forecast one category; None = all.")


async def forecast_month_end(ctx: ToolContext, args: ForecastArgs) -> ForecastOut:
    async with ctx.db.session(ctx.user_id) as s:
        if args.category:
            await FinanceService(s, ctx.user_id).category_by_name(args.category)
        return await InsightsService(s, ctx.user_id).forecast(today(), args.category)


class BudgetStatusArgs(BaseModel):
    pass


class BudgetStatusList(BaseModel):
    as_of: date
    budgets: list[BudgetStatus]


async def budget_status(ctx: ToolContext, args: BudgetStatusArgs) -> BudgetStatusList:
    now = today()
    async with ctx.db.session(ctx.user_id) as s:
        statuses = await AnalyticsService(s, ctx.user_id).budget_status(now)
    if not statuses:
        raise ToolError("no_budgets", "the user has no budgets", hint="offer to create one")
    return BudgetStatusList(as_of=now, budgets=statuses)


class CategoriesArgs(BaseModel):
    pass


class CategoryList(BaseModel):
    expense: list[str]
    income: list[str]
    transfer: list[str]


async def list_categories(ctx: ToolContext, args: CategoriesArgs) -> CategoryList:
    async with ctx.db.session(ctx.user_id) as s:
        categories = await FinanceService(s, ctx.user_id).list_categories()
    out: dict[str, list[str]] = {"expense": [], "income": [], "transfer": []}
    for c in categories:
        out[c.kind.value].append(c.name)
    return CategoryList(**{k: sorted(v) for k, v in out.items()})


READ_TOOLS: list[Tool] = [
    Tool(
        "get_spending_summary",
        "Total spending (or income) for a period, grouped by category, merchant, month or "
        "account, with optional category/merchant filters. Start here for 'how much did I spend'.",
        SpendingSummaryArgs,
        get_spending_summary,
        tags=frozenset({"analytics"}),
    ),
    Tool(
        "compare_periods",
        "Compare spending between two periods; returns totals and the biggest changes per group.",
        ComparePeriodsArgs,
        compare_periods,
        tags=frozenset({"analytics"}),
    ),
    Tool(
        "explain_month",
        "Explain why a month's spending differs from the average of previous months: category "
        "deltas and the largest transactions.",
        ExplainMonthArgs,
        explain_month,
        tags=frozenset({"analytics"}),
    ),
    Tool(
        "list_transactions",
        "List individual transactions matching filters (most recent or largest first).",
        ListTransactionsArgs,
        list_transactions,
        tags=frozenset({"analytics"}),
    ),
    Tool(
        "find_subscriptions",
        "Detect recurring subscriptions, their monthly cost and recent price changes.",
        SubscriptionsArgs,
        find_subscriptions,
        tags=frozenset({"insights"}),
    ),
    Tool(
        "detect_anomalies",
        "Find unusual transactions: likely duplicate (double) charges, amount spikes and rare "
        "merchants. Duplicates are listed first.",
        AnomaliesArgs,
        detect_anomalies,
        tags=frozenset({"insights"}),
    ),
    Tool(
        "forecast_month_end",
        "Project this month's total spending (overall or one category) and compare with budget.",
        ForecastArgs,
        forecast_month_end,
        tags=frozenset({"insights", "budget"}),
    ),
    Tool(
        "budget_status",
        "Current spend against each budget this period.",
        BudgetStatusArgs,
        budget_status,
        tags=frozenset({"budget"}),
    ),
    Tool(
        "list_categories",
        "The user's category names, by kind. Use before filtering or recategorising by name.",
        CategoriesArgs,
        list_categories,
        tags=frozenset({"analytics", "budget", "actions"}),
    ),
]
