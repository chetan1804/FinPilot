"""Capital gains and tax harvesting (ADR-0018) through the API and the agent tools, on Postgres.

Tests run with FINPILOT_TODAY 2026-12-10, so the current financial year is 2026-27.
"""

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

E = "INF000TAXEQ1,Taxtest Flexi Cap Fund - Direct Plan - Growth,T1"
DEBT = "INF000TAXDT1,Taxtest Short Duration Fund - Direct Plan - Growth,T2"
CSV = (
    "date,isin,scheme_name,folio,type,amount,units,nav,category\n"
    f"2024-05-06,{E},purchase,10000,1000,10,Equity Scheme - Flexi Cap Fund\n"
    f"2025-01-06,{E},purchase,10000,500,20,\n"
    f"2025-11-03,{E},purchase,30000,1000,30,\n"
    f"2026-05-04,{E},redemption,24000,600,40,\n"  # 600 units of the May 2024 lot: LTCG 18,000
    f"2026-11-02,{E},sip,5000,100,50,\n"  # latest NAV 50; this lot is short term
    f"2023-06-05,{DEBT},purchase,20000,1000,20,Debt Scheme - Short Duration Fund\n"
    f"2026-06-01,{DEBT},redemption,13000,500,26,\n"  # debt bought after Apr 2023: slab, 3,000
).encode()


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture(scope="module")
def registry() -> ToolRegistry:
    return default_registry()


@pytest.fixture
async def taxpayer(client: httpx.AsyncClient) -> dict[str, str]:
    who = await register_and_login(client, "taxpayer")
    headers = {"Authorization": who["Authorization"]}
    r = await client.post("/portfolio/import", headers=headers, files={"file": ("t.csv", CSV)})
    assert r.status_code == 201, r.text
    return headers


def _money(body: dict[str, object], *keys: str) -> list[Decimal]:
    return [Decimal(str(body[k])) for k in keys]


async def test_capital_gains_report(client: httpx.AsyncClient, taxpayer: dict[str, str]) -> None:
    r = await client.get("/portfolio/capital-gains", headers=taxpayer)
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["fy"] == "2026-27" and Decimal(g["slab_rate_pct"]) == 30
    assert _money(g, "ltcg_equity", "stcg_equity", "stcg_slab", "ltcg_other") == [
        18000, 0, 3000, 0,
    ]  # fmt: skip
    assert _money(g, "exemption_used", "exemption_left", "estimated_tax") == [
        18000, 107000, 900,
    ]  # fmt: skip
    assert [(s["term"], s["rate"], Decimal(s["gain"])) for s in g["realised"]] == [
        ("long", "12.5%", Decimal(18000)),
        ("short", "slab", Decimal(3000)),
    ]
    assert g["taxable"] == [
        {"term": "short", "group": "non_equity", "rate": "slab", "amount": "3000"}
    ]
    # ITR layout: one Schedule 112A line, and the period table adds up to the totals
    (line,) = g["schedule_112a"]
    assert line["isin"] == "INF000TAXEQ1" and line["fmv_2018"] is None
    assert _money(line, "gain", "cost") == [18000, Decimal(line["actual_cost"])]
    assert len(g["periods"]) == 5
    assert sum(Decimal(p["ltcg_equity"]) for p in g["periods"]) == 18000
    assert sum(Decimal(p["stcg_slab"]) for p in g["periods"]) == 3000

    r = await client.get("/portfolio/capital-gains.csv", headers=taxpayer)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="capital-gains-FY2026-27.csv"' in r.headers["content-disposition"]
    assert "Schedule 112A" in r.text and r.text.count("INF000TAXEQ1") == 2
    assert (await client.get("/portfolio/capital-gains.csv", params={"fy": "2025"},
                             headers=taxpayer)).status_code == 422  # fmt: skip

    r = await client.get("/portfolio/capital-gains", headers=taxpayer, params={"slab_rate_pct": 20})
    assert Decimal(r.json()["estimated_tax"]) == 600
    earlier = (
        await client.get("/portfolio/capital-gains", headers=taxpayer, params={"fy": "2025-26"})
    ).json()
    assert earlier["realised"] == [] and Decimal(earlier["estimated_tax"]) == 0
    assert earlier["available_years"] == ["2026-27", "2025-26"]

    for bad in ({"fy": "2025-27"}, {"fy": "FY26"}, {"slab_rate_pct": 60}):
        r = await client.get("/portfolio/capital-gains", headers=taxpayer, params=bad)
        assert r.status_code == 422, (bad, r.text)
    assert (await client.get("/portfolio/capital-gains")).status_code == 401


async def test_harvest_plan(client: httpx.AsyncClient, taxpayer: dict[str, str]) -> None:
    p = (await client.get("/portfolio/tax-harvest", headers=taxpayer)).json()
    assert p["fy"] == "2026-27" and p["as_of"] == "2026-12-10"
    assert _money(p, "ltcg_exemption", "realised_ltcg", "room") == [125000, 18000, 107000]
    # every long-term lot (400 + 500 + 1000 units at NAV 50) fits in the room; the Nov 2026
    # SIP lot is short term, so FIFO stops before it
    assert len(p["steps"]) == 1
    step = p["steps"][0]
    assert step["isin"] == "INF000TAXEQ1"
    assert _money(step, "units", "amount", "gain") == [1900, 95000, 51000]
    assert _money(p, "total_gain", "tax_avoided") == [51000, 6375]

    funds = {f["isin"]: f for f in p["unrealised"]}
    eq, debt = funds["INF000TAXEQ1"], funds["INF000TAXDT1"]
    assert _money(eq, "lt_value", "lt_gain", "st_value", "st_gain") == [95000, 51000, 5000, 0]
    assert eq["next_long_term_on"] is None  # the SIP lot turns long term in Nov 2027
    assert debt["tax_class"] == "debt" and Decimal(debt["lt_value"]) == 0
    assert any("12 months" in n for n in p["notes"])


async def test_seeded_demo_user(client: httpx.AsyncClient, seeded: dict[str, uuid.UUID]) -> None:
    r = await client.post(
        "/auth/login", json={"email": "asha@finpilot.dev", "password": "finpilot-demo-1"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    # Asha's one redemption (small cap, Oct 2025) realised 2,155 in total (see test_portfolio)
    g = (
        await client.get("/portfolio/capital-gains", headers=headers, params={"fy": "2025-26"})
    ).json()
    booked = sum(Decimal(s["gain"]) for s in g["realised"])
    assert booked == pytest.approx(2155, abs=3)
    assert {s["term"] for s in g["realised"]} <= {"short", "long"} and g["realised"]
    p = (await client.get("/portfolio/tax-harvest", headers=headers)).json()
    assert Decimal(p["room"]) == 125000
    assert p["steps"] and Decimal(p["total_gain"]) <= 125000
    assert all(f["tax_class"] in {"equity", "debt", "other"} for f in p["unrealised"])


async def test_tools(registry: ToolRegistry, db: Database, seeded: dict[str, uuid.UUID]) -> None:
    asha = ToolContext(user_id=seeded["asha"], db=db)
    r = await registry.invoke("capital_gains", {"fy": "2025-26", "slab_rate_pct": 20}, asha)
    assert r.ok and r.data is not None
    assert r.data["summary"]["fy"] == "2025-26" and r.data["summary"]["sales_count"] >= 1
    assert "isin" not in r.data["sales"][0]
    r = await registry.invoke("capital_gains", {"fy": "26-27"}, asha)
    assert not r.ok

    r = await registry.invoke("tax_harvest", {}, asha)
    assert r.ok and r.data is not None
    s = r.data["summary"]
    assert Decimal(s["room"]) == 125000 and r.data["steps"]
    assert s["steps_count"] == len(r.data["steps"])
    assert r.data["headline"].startswith("You can book ₹") and "stays unused" in r.data["headline"]
    assert Decimal(s["room_left_after_steps"]) == Decimal(s["room"]) - Decimal(s["total_gain"])

    nobody = await _user_without_funds(db)
    r = await registry.invoke("tax_harvest", {}, ToolContext(user_id=nobody, db=db))
    assert not r.ok and r.error is not None and r.error["error"] == "no_holdings"


async def _user_without_funds(db: Database) -> uuid.UUID:
    from sqlalchemy import text

    async with db.session() as s:
        uid: uuid.UUID = (
            await s.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, display_name, base_currency, "
                    "is_admin, data_version) VALUES (gen_random_uuid(), :e, 'x', 'n', 'INR', "
                    "false, 0) RETURNING id"
                ),
                {"e": f"notax-{uuid.uuid4().hex[:8]}@example.com"},
            )
        ).scalar_one()
    return uid
