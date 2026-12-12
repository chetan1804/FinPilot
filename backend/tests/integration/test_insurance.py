"""Insurance check (ADR-0025) through the tool and the API, on the seeded demo users."""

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


async def test_asha_is_short_on_life_and_health_cover(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    registry: ToolRegistry = default_registry()
    res = await registry.invoke("insurance_check", {}, ToolContext(user_id=seeded["asha"], db=db))
    assert res.ok and res.data is not None
    life, health = res.data["life"], res.data["health"]
    assert life["status"] == "short" and Decimal(life["have"]) == 10_000_000
    assert Decimal(life["need"]) == (
        Decimal(life["income_part"]) + Decimal(life["loans"]) - Decimal(life["savings"])
    )
    assert health["status"] == "short" and Decimal(health["employer"]) == 500_000
    assert Decimal(res.data["summary"]["yearly_premiums"]) == 13_800
    assert [s["name"] for s in res.data["suggestions"]] == ["LIC Premium"]  # not added on purpose
    assert res.data["headline"].startswith("Life cover: ₹1,00,00,000 against about ")

    upcoming = await registry.invoke(
        "upcoming_payments", {"days": 60}, ToolContext(user_id=seeded["asha"], db=db)
    )
    assert upcoming.ok and upcoming.data is not None
    premiums = [i for i in upcoming.data["items"] if i["kind"] == "insurance"]
    assert premiums and all(Decimal(i["amount"]) == 1_150 for i in premiums)


async def test_api_profile_and_policies(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "insurance")
    h = {"Authorization": who["Authorization"]}
    first = (await client.get("/insurance", headers=h)).json()
    assert first["profile"] is None and first["life"]["status"] == "not_needed"
    assert first["health"]["status"] == "none" and first["policies"] == []

    r = await client.put("/insurance/profile", json={"annual_income": "12 lakh", "dependents": 1},
                         headers=h)  # fmt: skip
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["income_source"] == "entered" and Decimal(body["income"]) == 1_200_000
    assert body["life"]["status"] == "none" and Decimal(body["life"]["need"]) == 12_000_000

    term = {"kind": "term", "name": "Term plan", "cover": "1.5 crore", "premium": 15000}
    r = await client.post("/insurance/policies", json=term, headers=h)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert r.json()["yearly_premium"] == "15000"
    health = {"kind": "health", "name": "Family floater", "cover": 1_000_000, "premium": 2_000,
              "frequency": "quarterly"}  # fmt: skip
    assert (await client.post("/insurance/policies", json=health, headers=h)).status_code == 201
    after = (await client.get("/insurance", headers=h)).json()
    assert after["life"]["status"] == "covered" and after["health"]["status"] == "covered"
    assert after["yearly_premiums"] == "23000"

    r = await client.put(f"/insurance/policies/{pid}", json={**term, "cover": 5_000_000},
                         headers=h)  # fmt: skip
    assert r.status_code == 200 and r.json()["cover"] == "5000000"
    assert (await client.get("/insurance", headers=h)).json()["life"]["status"] == "short"
    assert (await client.delete(f"/insurance/policies/{pid}", headers=h)).status_code == 204
    assert (await client.delete(f"/insurance/policies/{pid}", headers=h)).status_code == 404
    bad = {**term, "kind": "car"}
    assert (await client.post("/insurance/policies", json=bad, headers=h)).status_code == 422
    assert (await client.get("/insurance")).status_code == 401
