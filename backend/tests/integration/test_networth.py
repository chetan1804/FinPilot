"""Net worth (ADR-0020) through the API and the agent tools, on Postgres.
Tests run with FINPILOT_TODAY 2026-12-10."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.db.session import Database
from app.networth.valuation import accrue, amortise
from app.tools import ToolContext, ToolRegistry, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture(scope="module")
def registry() -> ToolRegistry:
    return default_registry()


async def _post(client: httpx.AsyncClient, h: dict[str, str], path: str, body: Any) -> Any:
    r = await client.post(path, json=body, headers=h)
    assert r.status_code in (200, 201), r.text
    return r.json()


@pytest.fixture
async def owner(client: httpx.AsyncClient) -> dict[str, str]:
    who = await register_and_login(client, "networth")
    return {"Authorization": who["Authorization"]}


async def test_items_value_and_status(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    h = owner
    empty = (await client.get("/net-worth", headers=h)).json()
    assert empty["lines"] == [] and Decimal(empty["net_worth"]) == 0 and empty["trend"] == []
    assert any("add what you own" in n for n in empty["notes"])

    acc = (await _post(client, h, "/accounts", {"name": "Savings"}))["id"]
    for posted, amount in [
        ("2026-06-30", "-9000"),
        ("2026-07-01", "20000"),
        ("2026-11-02", "-1000"),
    ]:
        await _post(client, h, "/transactions", {"account_id": acc, "posted_at": posted,
                                                 "amount": amount, "description": "x"})  # fmt: skip
    bank = await _post(client, h, "/net-worth/items", {
        "side": "asset", "kind": "bank", "name": "Savings", "amount": "50000",
        "as_of": "2026-06-30", "account_id": acc,
    })  # fmt: skip
    assert Decimal(bank["value"]) == 69000  # the 30 June debit is before as_of: not counted
    fd = await _post(client, h, "/net-worth/items", {
        "side": "asset", "kind": "fd", "name": "SBI FD", "amount": "200000",
        "as_of": "2025-12-10", "rate_pct": "7",
    })  # fmt: skip
    want_fd = accrue("fd", 200000, 7, date(2025, 12, 10), date(2026, 12, 10))
    assert Decimal(fd["value"]) == round(want_fd)
    loan = await _post(client, h, "/net-worth/items", {
        "side": "liability", "kind": "car_loan", "name": "Car loan", "amount": "300000",
        "as_of": "2026-06-10", "rate_pct": "9.5", "emi": "10000",
    })  # fmt: skip
    assert Decimal(loan["value"]) == round(amortise(300000, 9.5, 10000, 6))
    assert loan["months_left"] is not None and loan["months_left"] > 20

    st = (await client.get("/net-worth", headers=h)).json()
    assets = 69000 + round(want_fd)
    assert Decimal(st["assets"]) == assets and Decimal(st["liabilities"]) == Decimal(loan["value"])
    assert Decimal(st["net_worth"]) == assets - Decimal(loan["value"])
    assert Decimal(st["monthly_emi"]) == 10000 and Decimal(st["mutual_funds"]) == 0
    assert {a["key"] for a in st["allocation"]} == {"cash", "debt"}
    assert [t["month"] for t in st["trend"]] == ["2026-12"] and st["change_12m"] is None

    # update in place keeps the id; delete; 404s
    upd = await client.put(f"/net-worth/items/{loan['id']}", headers=h, json={
        "side": "liability", "kind": "car_loan", "name": "Car loan", "amount": "150000",
        "as_of": "2026-12-10", "rate_pct": "9.5", "emi": "10000",
    })  # fmt: skip
    assert upd.status_code == 200 and upd.json()["id"] == loan["id"]
    assert Decimal(upd.json()["value"]) == 150000
    assert (await client.delete(f"/net-worth/items/{loan['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"/net-worth/items/{loan['id']}", headers=h)).status_code == 404
    missing = await client.put(f"/net-worth/items/{loan['id']}", headers=h, json={
        "side": "asset", "kind": "gold", "name": "g", "amount": "1"})  # fmt: skip
    assert missing.status_code == 404

    bad = [
        {"side": "asset", "kind": "car_loan", "name": "x", "amount": "1"},
        {"side": "asset", "kind": "gold", "name": "x", "amount": "-1"},
        {"side": "asset", "kind": "gold", "name": "x", "amount": "1", "as_of": "2027-01-01"},
        {"side": "asset", "kind": "fd", "name": "x", "amount": "1", "rate_pct": "60"},
    ]
    for body in bad:
        r = await client.post("/net-worth/items", headers=h, json=body)
        assert r.status_code == 422, (body, r.text)
    other = await register_and_login(client, "networth-other")
    oh = {"Authorization": other["Authorization"]}
    body = {"side": "asset", "kind": "bank", "name": "x", "amount": "1", "account_id": acc}
    linked = await client.post("/net-worth/items", headers=oh, json=body)
    assert linked.status_code == 404  # someone else's account
    theirs = (await client.get("/net-worth", headers=oh)).json()
    assert theirs["lines"] == []
    r = await client.delete(f"/net-worth/items/{fd['id']}", headers=oh)
    assert r.status_code == 404
    assert (await client.get("/net-worth")).status_code == 401


async def test_seeded_demo_user_and_tools(
    registry: ToolRegistry, db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    asha = ToolContext(user_id=seeded["asha"], db=db)
    r = await registry.invoke("net_worth_status", {}, asha)
    assert r.ok and r.data is not None
    s = r.data["summary"]
    assert Decimal(s["net_worth"]) == Decimal(s["assets"]) - Decimal(s["liabilities"])
    assert Decimal(s["mutual_funds"]) > 0 and s["change_12m"] is not None
    head = r.data["headline"]
    assert head.startswith("Net worth: ₹") and "in the last 12 months" in head
    assert "Biggest loan: Car loan" in head and "EMIs left" in head
    assert [t["month"] for t in r.data["trend"]][-1] == "2026-12" and len(r.data["trend"]) == 12
    kinds = {ln["kind_label"] for ln in r.data["lines"]}
    assert {"Mutual funds", "Bank balance", "Fixed deposit", "PPF", "EPF", "Gold"} <= kinds

    preview = await registry.preview(
        "add_net_worth_item", {"kind": "fd", "name": "HDFC FD", "amount": "250000",
                               "rate_pct": "7.25"}, asha)  # fmt: skip
    assert preview.summary == "Add an asset: HDFC FD (Fixed deposit), ₹2,50,000"
    assert preview.details["rate_pct"] == "7.25" and "emi" not in preview.details


async def test_add_tool_after_approval(
    registry: ToolRegistry, db: Database, client: httpx.AsyncClient
) -> None:
    who = await register_and_login(client, "networth-tool")
    me = (await client.get("/auth/me", headers={"Authorization": who["Authorization"]})).json()
    ctx = ToolContext(user_id=uuid.UUID(me["id"]), db=db)
    r = await registry.invoke("net_worth_status", {}, ctx)
    assert r.ok and r.data is not None
    assert r.data["headline"].startswith("No assets or loans are recorded yet")
    preview = await registry.preview("add_net_worth_item", {
        "kind": "home_loan", "name": "Home loan", "amount": "2500000", "rate_pct": "8.5",
        "emi": "25000"}, ctx)  # fmt: skip
    assert preview.summary == "Add a liability: Home loan (Home loan), ₹25,00,000"
    done = await registry.invoke("add_net_worth_item", {
        "kind": "home_loan", "name": "Home loan", "amount": "2500000", "rate_pct": "8.5",
        "emi": "25000"}, ctx)  # fmt: skip
    assert done.ok and done.data is not None
    assert done.data["summary"].startswith("Net worth: -₹25,00,000")
