"""Portfolio health check (ADR-0021) through the API and the tool, on the seeded demo users."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest

from app.core.settings import Settings
from app.db.session import Database
from app.tools import ToolContext, ToolRegistry, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


async def test_rohans_regular_plan_and_asha_overlap(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    registry: ToolRegistry = default_registry()
    rohan = await registry.invoke(
        "portfolio_health", {}, ToolContext(user_id=seeded["rohan"], db=db)
    )
    assert rohan.ok and rohan.data is not None
    savings = rohan.data["direct_savings"]
    assert len(savings) == 1
    s = savings[0]
    assert "Regular Growth" in s["scheme_name"] and "Direct Growth" in s["direct_scheme_name"]
    assert Decimal(s["regular_ter_pct"]) == Decimal("1.65") and Decimal(
        s["direct_ter_pct"]
    ) == Decimal("0.60")
    assert Decimal(s["cost_per_year"]) == round(Decimal(s["value"]) * Decimal("0.0105"))
    kinds = [f["kind"] for f in rohan.data["findings"]]
    assert kinds[0] == "regular_plan" and "overlap" in kinds
    regular = rohan.data["findings"][0]
    assert regular["title"] == "Regular plan: Demo Mid Cap Fund"
    assert "capital gains tax and any exit load apply" in regular["detail"]
    head = rohan.data["headline"]
    assert (
        "1 regular plan(s) cost ₹" in head
        and "a year more than the same funds' direct plans" in head
    )
    assert Decimal(rohan.data["summary"]["regular_extra_per_year"]) == Decimal(s["cost_per_year"])

    asha = await registry.invoke("portfolio_health", {}, ToolContext(user_id=seeded["asha"], db=db))
    assert asha.ok and asha.data is not None
    assert asha.data["direct_savings"] == []
    top = asha.data["overlaps"][0]
    assert Decimal(top["pct"]) == Decimal("41.0") and top["common"] == 8
    titles = [f["title"] for f in asha.data["findings"]]
    assert "Demo Flexi Cap Fund and Demo ELSS Tax Saver Fund overlap 41%" in titles
    assert any(t.startswith("Aster Bank Ltd is ") and "of your equity funds" in t for t in titles)
    assert all(e["holding"] != "Demo Gold ETF (synthetic)" for e in asha.data["top_exposures"])
    assert asha.data["headline"].startswith("Health check of 6 funds worth ₹")
    assert Decimal(asha.data["summary"]["holdings_coverage_pct"]) == 100


async def test_api_shape_and_empty_user(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "health")
    h = {"Authorization": who["Authorization"]}
    r = await client.get("/portfolio/health", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["funds_count"] == 0 and body["findings"] == [] and body["weighted_ter_pct"] is None
    assert (await client.get("/portfolio/health")).status_code == 401
