"""Tools end to end against seeded synthetic data (FINPILOT_TODAY = 2026-12-10)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import Database
from app.tools import ToolContext, ToolRegistry, default_registry

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture(scope="module")
def registry() -> ToolRegistry:
    return default_registry()


@pytest.fixture
def asha(db: Database, seeded: dict[str, uuid.UUID]) -> ToolContext:
    return ToolContext(user_id=seeded["asha"], db=db)


async def test_spending_summary_last_month(registry: ToolRegistry, asha: ToolContext) -> None:
    r = await registry.invoke("get_spending_summary", {"period": "last_month"}, asha)
    assert r.ok and r.data is not None
    assert r.data["period"] == {"start": "2026-11-01", "end": "2026-11-30"}
    assert Decimal(r.data["total"]) > 0
    shares = sum(Decimal(g["share_pct"]) for g in r.data["groups"])
    assert shares <= Decimal("100.5")


async def test_compare_periods_shows_october_spike(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke(
        "compare_periods",
        {
            "period_a": "2026-09-01..2026-09-30",
            "period_b": "2026-10-01..2026-10-31",
        },
        asha,
    )
    assert r.ok and r.data is not None
    assert Decimal(r.data["delta"]) > Decimal("20000")


async def test_explain_month_and_list_transactions(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("explain_month", {"month": "2026-10"}, asha)
    assert r.ok and r.data is not None and r.data["month"] == "2026-10-01"
    assert r.data["largest_transactions"]
    largest = await registry.invoke(
        "list_transactions",
        {
            "period": "2026-10-01..2026-10-31",
            "sort": "largest",
            "limit": 3,
        },
        asha,
    )
    assert largest.ok and largest.data is not None and largest.data["returned"] == 3
    amounts = [abs(Decimal(t["amount"])) for t in largest.data["transactions"]]
    assert amounts == sorted(amounts, reverse=True)
    swiggy = await registry.invoke(
        "list_transactions", {"merchant": "swiggy", "period": "last_12_months"}, asha
    )
    assert swiggy.ok and swiggy.data is not None and swiggy.data["total_matching"] > 5
    assert all("swiggy" in (t["merchant"] or "") for t in swiggy.data["transactions"])


async def test_merchant_passed_as_category_becomes_a_merchant_filter(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    as_category = await registry.invoke(
        "get_spending_summary", {"period": "last_3_months", "category": "Zomato"}, asha
    )
    as_merchant = await registry.invoke(
        "get_spending_summary", {"period": "last_3_months", "merchant": "zomato"}, asha
    )
    assert as_category.ok and as_merchant.ok and as_category.data and as_merchant.data
    assert as_category.data["filters"] == {"merchant": "Zomato"}
    assert Decimal(as_category.data["total"]) == Decimal(as_merchant.data["total"]) > 0
    # neither a category nor a merchant: still the structured "unknown category" error
    r = await registry.invoke("get_spending_summary", {"category": "Yachts"}, asha)
    assert not r.ok and r.error is not None and r.error["error"] == "not_found"


async def test_unknown_category_is_a_structured_error(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("list_transactions", {"category": "Yachts"}, asha)
    assert not r.ok and r.error is not None
    assert r.error["error"] == "not_found"
    assert r.error["message"].startswith("unknown category 'Yachts'; categories are: ")
    assert "Rent" in r.error["message"]


async def test_insight_tools(registry: ToolRegistry, asha: ToolContext) -> None:
    subs = await registry.invoke("find_subscriptions", {}, asha)
    assert subs.ok and subs.data is not None
    netflix = [s for s in subs.data["subscriptions"] if s["merchant"] == "netflix"]
    assert netflix and netflix[0]["price_changes"]
    anomalies = await registry.invoke("detect_anomalies", {"lookback_days": 365}, asha)
    assert anomalies.ok and anomalies.data is not None
    found = anomalies.data["anomalies"]
    assert found[0]["kind"] == "duplicate"  # actionable first, regardless of date
    assert len({a["kind"] for a in found}) > 1
    dupes = await registry.invoke("detect_anomalies", {"kinds": ["duplicate"]}, asha)
    assert dupes.ok and dupes.data is not None and dupes.data["anomalies"]
    assert {a["kind"] for a in dupes.data["anomalies"]} == {"duplicate"}
    assert dupes.data["anomalies"][0]["merchant"] == "swiggy"
    forecast = await registry.invoke("forecast_month_end", {}, asha)
    assert forecast.ok and forecast.data is not None and forecast.data["month"] == "2026-12-01"
    cats = await registry.invoke("list_categories", {}, asha)
    assert cats.ok and cats.data is not None and "Groceries" in cats.data["expense"]


async def test_write_tool_preview_then_execute(
    registry: ToolRegistry, asha: ToolContext, db: Database
) -> None:
    args = {"category": "Groceries", "amount": "7500", "period": "monthly"}
    preview = await registry.preview("create_budget", args, asha)
    assert preview.summary == "Create a monthly budget of ₹7,500.00 for Groceries"
    done = await registry.invoke("create_budget", args, asha)
    assert done.ok and done.data is not None
    status = await registry.invoke("budget_status", {}, asha)
    assert status.ok and status.data is not None
    assert any(b["category"] == "Groceries" for b in status.data["budgets"])
    async with db.session(asha.user_id) as s:
        await s.execute(text("DELETE FROM budgets WHERE id = :i"), {"i": done.data["id"]})


async def test_recategorize_preview_and_no_change(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    listed = await registry.invoke(
        "list_transactions",
        {"merchant": "swiggy", "limit": 1, "period": "last_12_months"},
        asha,
    )
    assert listed.data is not None
    txn = listed.data["transactions"][0]
    same = await registry.invoke(
        "recategorize", {"transaction_id": txn["id"], "category": txn["category"]}, asha
    )
    assert not same.ok and same.error is not None and same.error["error"] == "no_change"
    preview = await registry.preview(
        "recategorize", {"transaction_id": txn["id"], "category": "Groceries"}, asha
    )
    assert preview.details["to"] == "Groceries"


async def test_tools_cannot_reach_other_users_rows(
    registry: ToolRegistry, db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    asha = ToolContext(user_id=seeded["asha"], db=db)
    rohan = ToolContext(user_id=seeded["rohan"], db=db)
    listed = await registry.invoke(
        "list_transactions", {"limit": 1, "period": "last_12_months"}, asha
    )
    assert listed.data is not None
    stolen = await registry.invoke(
        "recategorize",
        {"transaction_id": listed.data["transactions"][0]["id"], "category": "Groceries"},
        rohan,
    )
    assert not stolen.ok and stolen.error is not None and stolen.error["error"] == "not_found"


async def test_safe_sql_tool_without_service_is_unavailable(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("run_safe_sql", {"question": "weekday spend?"}, asha)
    assert r.error is not None and r.error["error"] == "unavailable"


async def test_add_transaction_and_goal_flow(
    registry: ToolRegistry, asha: ToolContext, db: Database
) -> None:
    args = {
        "amount": "250",
        "description": "Chai with team",
        "category": "Food & Dining",
        "posted_at": "2026-12-09",
    }
    preview = await registry.preview("add_transaction", args, asha)
    assert preview.summary.startswith("Add 'Chai with team': ₹250.00 spent on 2026-12-09")
    done = await registry.invoke("add_transaction", args, asha)
    assert done.ok and done.data is not None
    bad_account = await registry.invoke("add_transaction", {**args, "account": "Nope"}, asha)
    assert bad_account.error is not None and bad_account.error["error"] == "not_found"
    assert "accounts:" in bad_account.error["hint"]

    past = await registry.invoke(
        "set_goal", {"name": "Trip", "target_amount": "50000", "target_date": "2026-01-01"}, asha
    )
    assert past.error is not None and "future" in past.error["message"]
    goal = await registry.invoke(
        "set_goal", {"name": "Trip", "target_amount": "50000", "target_date": "2027-06-01"}, asha
    )
    assert goal.ok and goal.data is not None
    assert goal.data["summary"] == "Create goal 'Trip': save ₹50,000.00 by 2027-06-01"
    async with db.session(asha.user_id) as s:
        await s.execute(text("DELETE FROM transactions WHERE id = :i"), {"i": done.data["id"]})
        await s.execute(text("DELETE FROM goals WHERE id = :i"), {"i": goal.data["id"]})


async def test_recategorize_executes_and_records_correction(
    registry: ToolRegistry, asha: ToolContext, db: Database
) -> None:
    listed = await registry.invoke(
        "list_transactions",
        {"merchant": "swiggy", "limit": 1, "period": "last_12_months"},
        asha,
    )
    assert listed.data is not None
    txn = listed.data["transactions"][0]
    moved = await registry.invoke(
        "recategorize", {"transaction_id": txn["id"], "category": "Groceries"}, asha
    )
    assert moved.ok and moved.data is not None and "to Groceries" in moved.data["summary"]
    async with db.session(asha.user_id) as s:
        n = (
            await s.execute(
                text("SELECT count(*) FROM category_corrections WHERE transaction_id = :i"),
                {"i": txn["id"]},
            )
        ).scalar_one()
        assert n == 1
    back = await registry.invoke(
        "recategorize", {"transaction_id": txn["id"], "category": txn["category"]}, asha
    )
    assert back.ok
