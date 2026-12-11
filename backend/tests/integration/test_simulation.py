"""What-if simulator tools and endpoints (ADR-0016) on seeded data (FINPILOT_TODAY 2026-12-10)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest

from app.core.settings import Settings
from app.db.session import Database
from app.tools import ToolContext, ToolRegistry, default_registry

pytestmark = pytest.mark.integration

LOAN = {"loan_outstanding": "30 lakh", "loan_rate_pct": 8.5, "remaining_years": 15}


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


async def test_prepay_vs_invest_reads_lakh_and_echoes_assumptions(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("simulate_prepay_vs_invest", {**LOAN, "lump_sum": "2 lakh"}, asha)
    assert r.ok and r.data is not None
    a = r.data["assumptions"]
    assert Decimal(a["loan_outstanding"]) == 3_000_000
    assert Decimal(a["lump_sum"]) == 200_000
    assert a["remaining_months"] == 180
    assert Decimal(r.data["interest_saved"]) == 460_119
    assert r.data["months_saved"] == 22
    assert Decimal(r.data["breakeven_return_pct"]) == Decimal("8.84")
    assert r.data["ahead_at_assumed_return"] == "invest"
    assert len(r.data["yearly"]) == 10
    assert "not a recommendation" in r.data["disclaimer"]


async def test_missing_loan_details_ask_instead_of_guessing(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("simulate_prepay_vs_invest", {"lump_sum": 200000}, asha)
    assert not r.ok and r.error is not None
    assert r.error["error"] == "missing_loan_details"
    assert "remaining_years" in r.error["message"]
    assert "Never guess" in r.error["hint"]


async def test_unpayable_scenario_is_a_structured_error(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("simulate_prepay_vs_invest", {**LOAN, "lump_sum": "40 lakh"}, asha)
    assert not r.ok and r.error is not None
    assert r.error["error"] == "invalid_scenario"


async def test_project_sip(registry: ToolRegistry, asha: ToolContext) -> None:
    r = await registry.invoke(
        "project_sip", {"monthly_amount": "10k", "expected_return_pct": 12, "years": 10}, asha
    )
    assert r.ok and r.data is not None
    assert Decimal(r.data["total_invested"]) == 1_200_000
    assert Decimal(r.data["final_value"]) == 2_219_300
    assert Decimal(r.data["gains"]) == 1_019_300
    assert Decimal(r.data["final_value_today_money"]) < Decimal(r.data["final_value"])


async def test_monthly_cash_flow_uses_the_users_own_months(
    registry: ToolRegistry, asha: ToolContext
) -> None:
    r = await registry.invoke("monthly_cash_flow", {"months": 3}, asha)
    assert r.ok and r.data is not None
    assert [m["month"] for m in r.data["months"]] == ["2026-09", "2026-10", "2026-11"]
    assert all(Decimal(m["income"]) > 0 for m in r.data["months"])
    for m in r.data["months"]:
        assert Decimal(m["surplus"]) == Decimal(m["income"]) - Decimal(m["spending"])


async def test_monthly_cash_flow_without_transactions(registry: ToolRegistry, db: Database) -> None:
    stranger = ToolContext(user_id=uuid.uuid4(), db=db)
    r = await registry.invoke("monthly_cash_flow", {}, stranger)
    assert not r.ok and r.error is not None
    assert r.error["error"] == "no_transactions"


async def test_simulate_endpoints(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    body = {**LOAN, "lump_sum": 200000, "expected_return_pct": 8, "years": 10}
    r = await client.post("/simulate/prepay-vs-invest", json=body, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["ahead_at_assumed_return"] == "prepay"  # 8% is below the 8.84% breakeven

    r = await client.post("/simulate/sip", json={"monthly_amount": 5000, "years": 5}, headers=auth)
    assert r.status_code == 200, r.text
    assert len(r.json()["yearly"]) == 5

    r = await client.post("/simulate/prepay-vs-invest", json={"lump_sum": 1}, headers=auth)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_failed"


async def test_simulate_requires_auth(client: httpx.AsyncClient) -> None:
    r = await client.post("/simulate/sip", json={"monthly_amount": 5000})
    assert r.status_code == 401
