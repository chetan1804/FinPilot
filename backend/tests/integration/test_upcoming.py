"""Upcoming payments (ADR-0024) through the tool and the API, on the seeded demo users."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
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


async def test_asha_sees_sips_bills_emis_and_tax_dates(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    registry: ToolRegistry = default_registry()
    res = await registry.invoke(
        "upcoming_payments", {"days": 60}, ToolContext(user_id=seeded["asha"], db=db)
    )
    assert res.ok and res.data is not None
    items, s = res.data["items"], res.data["summary"]
    kinds = {i["kind"] for i in items}
    assert {"sip", "bill", "subscription", "emi", "tax"} <= kinds
    names = {i["name"] for i in items}
    assert "Car loan" in names  # from net worth, with its EMI day
    assert not any("coin sip" in n.lower() for n in names)  # shown per fund instead
    sips = {i["name"] for i in items if i["kind"] == "sip"}
    assert len(sips) == 4 and all("(synthetic)" not in n for n in sips)
    on = date.fromisoformat(s["as_of"])
    upcoming = [i for i in items if i["status"] == "upcoming" and i["amount"] is not None]
    assert all(on <= date.fromisoformat(i["date"]) <= on + timedelta(days=60) for i in upcoming)
    assert Decimal(s["due_window"]) == sum(Decimal(i["amount"]) for i in upcoming)
    assert Decimal(s["bank_balance"]) - Decimal(s["due_window"]) == Decimal(s["after_window"])
    assert all(i["status"] == "upcoming" for i in items if i["kind"] in ("emi", "tax"))
    assert res.data["headline"].startswith(f"{_inr(s['due_window'])} is due in the next 60 days")


def _inr(v: str) -> str:
    from app.tools.upcoming_tools import inr

    return inr(Decimal(v))


async def test_api_lists_a_loan_emi_by_its_day(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "upcoming")
    h = {"Authorization": who["Authorization"]}
    empty = (await client.get("/upcoming", headers=h)).json()
    assert empty["items"] == [] or all(i["kind"] == "tax" for i in empty["items"])
    assert empty["bank_balance"] is None and empty["low_balance"] is False

    loan = {"side": "liability", "kind": "home_loan", "name": "Home loan", "amount": 2_500_000,
            "rate_pct": 8.5, "emi": 25_000}  # fmt: skip
    r = await client.post("/net-worth/items", json={**loan, "emi_day": 10, "side": "asset",
                                                    "kind": "bank"}, headers=h)  # fmt: skip
    assert r.status_code == 422
    r = await client.post("/net-worth/items", json=loan, headers=h)
    assert r.status_code in (200, 201), r.text
    no_day = (await client.get("/upcoming", headers=h)).json()
    assert any("EMI day" in n for n in no_day["notes"])

    item_id = r.json()["id"]
    r = await client.put(f"/net-worth/items/{item_id}", json={**loan, "emi_day": 31}, headers=h)
    assert r.status_code == 200 and r.json()["emi_day"] == 31
    bank = {"side": "asset", "kind": "bank", "name": "Savings", "amount": 20_000}
    assert (await client.post("/net-worth/items", json=bank, headers=h)).status_code in (200, 201)

    u = (await client.get("/upcoming", params={"days": 62}, headers=h)).json()
    emis = [i for i in u["items"] if i["kind"] == "emi"]
    assert len(emis) == 2 and all(Decimal(i["amount"]) == 25_000 for i in emis)
    assert {date.fromisoformat(i["date"]).day for i in emis} <= {28, 29, 30, 31}
    assert Decimal(u["after_window"]) == 20_000 - 50_000
    assert (await client.get("/upcoming", params={"days": 3}, headers=h)).status_code == 422
    assert (await client.get("/upcoming")).status_code == 401
