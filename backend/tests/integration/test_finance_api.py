from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.db.reference import system_category_id

pytestmark = pytest.mark.integration

FOOD = str(system_category_id("Food & Dining"))
GROCERIES = str(system_category_id("Groceries"))


async def _account(client: httpx.AsyncClient, auth: dict[str, str], name: str = "HDFC") -> str:
    r = await client.post(
        "/accounts", json={"name": name, "institution": "HDFC Bank"}, headers=auth
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _txn(
    client: httpx.AsyncClient, auth: dict[str, str], account: str, **overrides: Any
) -> dict[str, Any]:
    body = {
        "account_id": account,
        "posted_at": "2026-11-03",
        "amount": "-450.00",
        "description": "UPI/SWIGGY/123456789/swiggy@icici",
    } | overrides
    r = await client.post("/transactions", json=body, headers=auth)
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_accounts_crud(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    acc = await _account(client, auth)
    dup = await client.post("/accounts", json={"name": "hdfc"}, headers=auth)
    assert dup.status_code == 409
    r = await client.patch(f"/accounts/{acc}", json={"name": "HDFC Salary"}, headers=auth)
    assert r.json()["name"] == "HDFC Salary"
    assert len((await client.get("/accounts", headers=auth)).json()) == 1
    assert (await client.delete(f"/accounts/{acc}", headers=auth)).status_code == 204
    assert (await client.get("/accounts", headers=auth)).json() == []


async def test_system_categories_visible(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    cats = (await client.get("/categories", headers=auth)).json()
    names = {c["name"] for c in cats}
    assert {"Food & Dining", "Groceries", "Salary", "Subscriptions"} <= names
    assert all(c["is_system"] for c in cats)
    r = await client.post("/categories", json={"name": "Pets"}, headers=auth)
    assert r.status_code == 201 and r.json()["is_system"] is False


async def test_transaction_crud_and_filters(
    client: httpx.AsyncClient, auth: dict[str, str]
) -> None:
    acc = await _account(client, auth)
    t1 = await _txn(client, auth, acc)
    assert t1["merchant_norm"] == "swiggy"
    assert t1["category_source"] == "none"
    await _txn(
        client, auth, acc, amount="85000", description="NEFT CR-ACME-SALARY", posted_at="2026-11-01"
    )
    await _txn(
        client,
        auth,
        acc,
        amount="-1200",
        description="UPI/BIGBASKET/1/bb@axis",
        category_id=GROCERIES,
        posted_at="2026-10-15",
    )

    page = (await client.get("/transactions", headers=auth)).json()
    assert page["total"] == 3
    assert [i["posted_at"] for i in page["items"]] == ["2026-11-03", "2026-11-01", "2026-10-15"]

    debits = (await client.get("/transactions?direction=debit", headers=auth)).json()
    assert debits["total"] == 2
    nov = (
        await client.get("/transactions?date_from=2026-11-01&date_to=2026-11-30", headers=auth)
    ).json()
    assert nov["total"] == 2
    swiggy = (await client.get("/transactions?merchant=swig", headers=auth)).json()
    assert swiggy["total"] == 1
    big = (await client.get("/transactions?min_amount=1000", headers=auth)).json()
    assert big["total"] == 2
    paged = (await client.get("/transactions?limit=1&offset=1", headers=auth)).json()
    assert len(paged["items"]) == 1 and paged["total"] == 3

    r = await client.delete(f"/transactions/{t1['id']}", headers=auth)
    assert r.status_code == 204
    assert (await client.get(f"/transactions/{t1['id']}", headers=auth)).status_code == 404


async def test_zero_amount_rejected(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    acc = await _account(client, auth)
    r = await client.post(
        "/transactions",
        json={"account_id": acc, "posted_at": "2026-11-03", "amount": "0", "description": "x"},
        headers=auth,
    )
    assert r.status_code == 422


async def test_recategorize_records_correction(
    client: httpx.AsyncClient, auth: dict[str, str]
) -> None:
    acc = await _account(client, auth)
    t = await _txn(client, auth, acc)
    r = await client.patch(f"/transactions/{t['id']}", json={"category_id": FOOD}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["category_name"] == "Food & Dining"
    assert body["category_source"] == "user"
    assert body["category_confidence"] == 1.0


async def test_budgets_and_goals(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    r = await client.post(
        "/budgets",
        json={"category_id": FOOD, "amount": "8000", "starts_on": "2026-12-17"},
        headers=auth,
    )
    assert r.status_code == 201
    assert r.json()["starts_on"] == "2026-12-01"
    assert (
        await client.post(
            "/budgets", json={"amount": "-5", "starts_on": "2026-12-01"}, headers=auth
        )
    ).status_code == 422
    assert len((await client.get("/budgets", headers=auth)).json()) == 1
    g = await client.post(
        "/goals", json={"name": "Emergency fund", "target_amount": "300000"}, headers=auth
    )
    assert g.status_code == 201
    assert (await client.delete(f"/goals/{g.json()['id']}", headers=auth)).status_code == 204
    assert (await client.delete(f"/budgets/{r.json()['id']}", headers=auth)).status_code == 204


async def test_users_cannot_see_each_others_data(client: httpx.AsyncClient) -> None:
    from tests.conftest import register_and_login

    a = await register_and_login(client, "tenant_a")
    b = await register_and_login(client, "tenant_b")
    ha, hb = {"Authorization": a["Authorization"]}, {"Authorization": b["Authorization"]}
    acc = await _account(client, ha)
    t = await _txn(client, ha, acc)

    assert (await client.get(f"/transactions/{t['id']}", headers=hb)).status_code == 404
    assert (await client.get("/transactions", headers=hb)).json()["total"] == 0
    assert (
        await client.patch(f"/transactions/{t['id']}", json={"notes": "pwned"}, headers=hb)
    ).status_code == 404
    assert (await client.delete(f"/accounts/{acc}", headers=hb)).status_code == 404
    # B cannot post into A's account either.
    r = await client.post(
        "/transactions",
        json={"account_id": acc, "posted_at": "2026-11-03", "amount": "-1", "description": "x"},
        headers=hb,
    )
    assert r.status_code == 404
    # B's private category is invisible to A.
    cat = await client.post("/categories", json={"name": "Secret"}, headers=hb)
    assert (
        await client.patch(
            f"/transactions/{t['id']}", json={"category_id": cat.json()["id"]}, headers=ha
        )
    ).status_code == 404
