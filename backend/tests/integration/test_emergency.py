"""Emergency fund check (ADR-0026) through the tool and the API."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest

from app.core.settings import Settings
from app.db.session import Database
from app.tools import ToolContext, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


async def test_asha_emergency_fund(db: Database, seeded: dict[str, uuid.UUID]) -> None:
    res = await default_registry().invoke(
        "emergency_fund", {}, ToolContext(user_id=seeded["asha"], db=db)
    )
    assert res.ok and res.data is not None
    s = res.data["summary"]
    tiers = {t["tier"]: Decimal(t["value"]) for t in res.data["tiers"]}
    assert Decimal(s["have"]) == sum(tiers.values())
    assert tiers["instant"] > 0 and tiers["fd"] > 0
    # her short duration fund is linked to the house goal, so it is left out
    assert tiers["days"] == 0 and any("linked to a goal" in n for n in res.data["notes"])
    assert any('"Emergency fund" goal' in n for n in res.data["notes"])
    # Asha has 2 dependents in her insurance profile, so the target is 9 months
    assert s["target_months"] == 9 and s["target_source"] == "dependents"
    assert Decimal(s["monthly_need"]) == Decimal(s["monthly_expenses"]) + Decimal(s["monthly_emis"])
    assert Decimal(s["monthly_emis"]) > 0  # the car loan
    assert Decimal(s["target"]) == Decimal(s["monthly_need"]) * 9
    assert res.data["headline"].startswith("Emergency fund: ")
    assert "against a target of 9 months" in res.data["headline"]
    names = {x["name"] for x in res.data["sources"]}
    assert not any("(synthetic)" in n for n in names)


async def test_api(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "emergency")
    h = {"Authorization": who["Authorization"]}
    body = (await client.get("/emergency-fund", headers=h)).json()
    assert body["status"] == "no_spending" and body["target_months"] == 6
    assert body["target_source"] == "default" and body["have"] == "0"

    r = await client.post("/net-worth/items", headers=h, json={
        "side": "asset", "kind": "bank", "name": "Savings", "amount": 90000, "as_of": "2026-12-01",
    })  # fmt: skip
    assert r.status_code == 201, r.text
    body = (await client.get("/emergency-fund", headers=h, params={"months": 3})).json()
    assert body["target_months"] == 3 and body["target_source"] == "chosen"
    assert body["have"] == "90000" and body["sources"][0]["tier"] == "instant"
    for bad in (0, 25):
        r = await client.get("/emergency-fund", headers=h, params={"months": bad})
        assert r.status_code == 422
    assert (await client.get("/emergency-fund")).status_code == 401
