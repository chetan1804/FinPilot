"""Retirement planner (ADR-0023) through the API and the tool, on the seeded demo users."""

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


async def test_asha_counts_epf_ppf_and_her_retirement_fund(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    registry: ToolRegistry = default_registry()
    ctx = ToolContext(user_id=seeded["asha"], db=db)
    res = await registry.invoke("retirement_status", {}, ctx)
    assert res.ok and res.data is not None
    s = res.data["summary"]
    assert (
        s["retire_age"] == 58 and s["life_expectancy"] == 85 and s["expenses_source"] == "spending"
    )
    kinds = sorted(x["kind"] for x in res.data["sources"])
    assert kinds == ["epf", "fund", "ppf"]  # the FD and gold don't count; goal funds neither
    fund = next(x for x in res.data["sources"] if x["kind"] == "fund")
    assert "ELSS" in fund["name"] and Decimal(fund["rate_pct"]) == 12
    assert Decimal(s["monthly_sip"]) == 9_600  # the ELSS has no running SIP: contribution only
    assert sum(Decimal(x["value"]) for x in res.data["sources"]) == Decimal(s["corpus_today"])
    assert [o["retire_age"] for o in res.data["options"]] == [53, 58, 63]
    assert res.data["headline"].startswith("Retiring at 58 in ")

    earlier = await registry.invoke(
        "retirement_status", {"retire_age": 55, "monthly_expenses": "60k"}, ctx
    )
    assert earlier.ok and earlier.data is not None
    e = earlier.data["summary"]
    assert e["retire_age"] == 55 and Decimal(e["monthly_expenses"]) == 60_000
    assert e["expenses_source"] == "entered"

    rohan = await registry.invoke(
        "retirement_status", {}, ToolContext(user_id=seeded["rohan"], db=db)
    )
    assert rohan.ok and rohan.data is not None
    assert rohan.data["summary"]["status"] == "not_set_up"
    assert rohan.data["headline"].startswith("No retirement plan yet.")


async def test_api_save_and_try_ages(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "retire")
    h = {"Authorization": who["Authorization"]}
    first = (await client.get("/retirement", headers=h)).json()
    assert first["status"] == "not_set_up" and first["plan"] is None

    bad = {"birth_year": 1990, "isins": ["INF0DEMO0001"]}
    r = await client.put("/retirement", json=bad, headers=h)
    assert r.status_code == 422 and "not a fund you hold" in r.text
    r = await client.put("/retirement", json={"birth_year": 1960, "retire_age": 60}, headers=h)
    assert r.status_code == 422 and "current age" in r.text
    plan = {"birth_year": 1990, "retire_age": 60, "monthly_expenses": 50000, "step_up_pct": 5}
    r = await client.put("/retirement", json=plan, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "behind" and body["expenses_source"] == "entered"
    assert body["corpus_today"] == "0" and Decimal(body["required_sip"]) > 0
    tried = (await client.get("/retirement", params={"retire_age": 65}, headers=h)).json()
    assert tried["retire_age"] == 65 and Decimal(tried["required_sip"]) < Decimal(
        body["required_sip"]
    )
    assert (await client.get("/retirement", headers=h)).json()["retire_age"] == 60  # not saved
    assert (
        await client.get("/retirement", params={"retire_age": 20}, headers=h)
    ).status_code == 422
    assert (await client.get("/retirement")).status_code == 401
