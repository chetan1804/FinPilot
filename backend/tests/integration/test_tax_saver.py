"""Tax saver (ADR-0019) through the API and the agent tools, on Postgres.

Tests run with FINPILOT_TODAY 2026-12-10: the current financial year is 2026-27.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.db.reference import system_category_id
from app.db.session import Database
from app.taxes.income import Profile, compute
from app.tools import ToolContext, ToolRegistry, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration

SALARY = str(system_category_id("Salary"))
INTEREST = str(system_category_id("Interest"))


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
async def taxpayer(client: httpx.AsyncClient) -> dict[str, str]:
    """A user with FY 2026-27 salary credits, an LIC and a health premium, savings interest."""
    who = await register_and_login(client, "taxsaver")
    h = {"Authorization": who["Authorization"]}
    acc = (await _post(client, h, "/accounts", {"name": "Salary account"}))["id"]
    rows: list[tuple[str, str, str, str | None]] = [
        (f"2026-{m:02d}-01", "120000", "NEFT CR-ACME-SALARY", SALARY) for m in range(4, 12)
    ]
    rows += [
        ("2026-06-25", "-30000", "LIC PREMIUM 4455", None),
        ("2026-07-12", "-20000", "STAR HEALTH INSURANCE RENEWAL", None),
        ("2026-09-28", "1500", "SB INT PD:QTR", INTEREST),
        ("2025-12-20", "-15000", "LIC PREMIUM OLD YEAR", None),  # FY 2025-26: not counted
    ]
    for posted, amount, desc, cat in rows:
        body = {"account_id": acc, "posted_at": posted, "amount": amount, "description": desc}
        await _post(client, h, "/transactions", body | ({"category_id": cat} if cat else {}))
    return h


async def test_status_finds_deductions_and_compares(
    client: httpx.AsyncClient, taxpayer: dict[str, str]
) -> None:
    st = (await client.get("/tax-saver", headers=taxpayer)).json()
    assert st["fy"] == "2026-27" and st["days_left"] == 111
    assert st["salary_source"] == "estimated" and Decimal(st["salary"]) == 1_440_000
    assert Decimal(st["salary_monthly_credit"]) == 120_000 and Decimal(st["other_income"]) == 1500
    items = [
        (i["section"], i["label"], int(Decimal(i["amount"])), i["source"]) for i in st["items"]
    ]
    assert items == [
        ("80C", "Life insurance premium", 30000, "bank"),
        ("80D_self", "Health insurance premium", 20000, "bank"),
    ]
    assert Decimal(st["used_80c"]) == 30000 and Decimal(st["left_80c"]) == 120000
    sections = {s["section"]: s for s in st["sections"]}
    assert Decimal(sections["80TTA"]["claimed"]) == 1500
    assert Decimal(sections["80D_parents"]["limit"]) == 25000

    c = st["comparison"]
    old = compute("2026-27", "old", Profile(1_440_000, 1500, 1500),
                  {"80C": 30000, "80D_self": 20000})  # fmt: skip
    new = compute("2026-27", "new", Profile(1_440_000, 1500, 1500))
    assert Decimal(c["old"]["tax"]) == round(old.tax) and Decimal(c["new"]["tax"]) == round(new.tax)
    assert c["better"] == "new" and Decimal(c["saving"]) == round(old.tax - new.tax)
    assert any("estimated from take-home" in n for n in st["notes"])
    assert any("Budget 2026" in n for n in st["notes"])


async def test_profile_entries_and_exclusions(
    client: httpx.AsyncClient, taxpayer: dict[str, str]
) -> None:
    h = taxpayer
    r = await client.put("/tax-saver/profile", headers=h,
                         json={"annual_salary": 1800000, "parents_senior": True})  # fmt: skip
    st = r.json()
    assert r.status_code == 200 and st["salary_source"] == "entered"
    assert Decimal(st["salary"]) == 1_800_000 and st["parents_senior"] is True
    assert (
        Decimal(next(s for s in st["sections"] if s["section"] == "80D_parents")["limit"]) == 50000
    )

    epf = await _post(client, h, "/tax-saver/entries",
                      {"section": "80C", "label": "EPF", "amount": "86400"})  # fmt: skip
    assert epf["source"] == "manual" and epf["id"]
    st = (await client.get("/tax-saver", headers=h)).json()
    assert Decimal(st["used_80c"]) == 116400

    lic = next(i for i in st["items"] if i["label"] == "Life insurance premium")
    st = await _post(client, h, "/tax-saver/exclusions", {"key": lic["key"], "label": "LIC"})
    assert Decimal(st["used_80c"]) == 86400
    assert [i["key"] for i in st["excluded"]] == [lic["key"]]
    missing = await client.post("/tax-saver/exclusions", headers=h, json={"key": "txn:nope"})
    assert missing.status_code == 404
    r = await client.delete("/tax-saver/exclusions", headers=h, params={"key": lic["key"]})
    assert (
        r.status_code == 200
        and Decimal(r.json()["used_80c"]) == 116400
        and not r.json()["excluded"]
    )

    assert (await client.delete(f"/tax-saver/entries/{epf['id']}", headers=h)).status_code == 204
    assert (await client.delete(f"/tax-saver/entries/{epf['id']}", headers=h)).status_code == 404
    st = (await client.get("/tax-saver", headers=h)).json()
    assert Decimal(st["used_80c"]) == 30000

    # last year: only the old LIC premium, and no salary credits that year
    last = (await client.get("/tax-saver", headers=h, params={"fy": "2025-26"})).json()
    assert [Decimal(i["amount"]) for i in last["items"]] == [15000]
    assert last["salary_source"] == "none" and last["comparison"] is None and last["days_left"] == 0

    bad: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/tax-saver", {"params": {"fy": "2023-24"}}),
        ("GET", "/tax-saver", {"params": {"fy": "26-27"}}),
        ("POST", "/tax-saver/entries", {"json": {"section": "80Z", "label": "x", "amount": 1}}),
        ("POST", "/tax-saver/entries", {"json": {"section": "80C", "label": "x", "amount": 0}}),
        ("PUT", "/tax-saver/profile", {"json": {"annual_salary": -5}}),
    ]
    for method, path, kw in bad:
        r = await client.request(method, path, headers=h, **kw)
        assert r.status_code == 422, (path, kw, r.text)
    assert (await client.get("/tax-saver")).status_code == 401


async def test_other_users_see_nothing(client: httpx.AsyncClient, taxpayer: dict[str, str]) -> None:
    await _post(client, taxpayer, "/tax-saver/entries",
                {"section": "24B", "label": "Home loan interest", "amount": "150000"})  # fmt: skip
    other = await register_and_login(client, "taxsaver-other")
    st = (await client.get("/tax-saver", headers={"Authorization": other["Authorization"]})).json()
    assert st["items"] == [] and st["salary_source"] == "none" and Decimal(st["used_80c"]) == 0


async def test_seeded_demo_user_and_tools(
    registry: ToolRegistry, db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    asha = ToolContext(user_id=seeded["asha"], db=db)
    r = await registry.invoke("tax_saver_status", {}, asha)
    assert r.ok and r.data is not None
    assert Decimal(r.data["summary"]["used_80c"]) == 86400  # the seeded EPF entry
    assert r.data["headline"].startswith("80C: ₹86,400 of ₹1,50,000 used, ₹63,600 left, 111 days")
    assert "estimated from take-home credits" in r.data["headline"]
    assert "The new regime costs" in r.data["headline"]

    last = await registry.invoke("tax_saver_status", {"fy": "2025-26"}, asha)
    assert last.ok and last.data is not None
    labels = {(i["label"], i["source"]) for i in last.data["items"]}
    assert labels == {("ELSS investment", "portfolio"), ("Life insurance premium", "bank")}

    r = await registry.invoke("compare_regimes", {"annual_salary": "1800000"}, asha)
    assert r.ok and r.data is not None
    assert r.data["better"] == "new" and r.data["headline"].startswith("On a salary of ₹18,00,000")
    r = await registry.invoke("compare_regimes", {"annual_salary": "1000000",
                                                  "extra_deductions": "63600"}, asha)  # fmt: skip
    assert r.ok and r.data is not None
    assert Decimal(r.data["assumptions"]["old_regime_deductions"]) >= 150000

    preview = await registry.preview("set_tax_salary", {"annual_salary": "2100000"}, asha)
    assert preview.summary == "Save a gross salary of ₹21,00,000 for FY 2026-27"
    preview = await registry.preview(
        "add_tax_deduction", {"section": "24B", "label": "Home loan interest", "amount": "180000"},
        asha,
    )  # fmt: skip
    assert preview.summary == "Add ₹1,80,000 under 24B (Home loan interest) for FY 2026-27"


async def test_write_tools_after_approval(registry: ToolRegistry, db: Database) -> None:
    from sqlalchemy import text

    async with db.session() as s:
        uid = (
            await s.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, display_name, base_currency, "
                    "is_admin, data_version) VALUES (gen_random_uuid(), :e, 'x', 'n', 'INR', "
                    "false, 0) RETURNING id"
                ),
                {"e": f"taxtool-{uuid.uuid4().hex[:8]}@example.com"},
            )
        ).scalar_one()
    ctx = ToolContext(user_id=uid, db=db)
    r = await registry.invoke("tax_saver_status", {}, ctx)
    assert r.ok and r.data is not None and r.data["comparison"] is None
    assert "No salary is known yet" in r.data["headline"]
    done = await registry.invoke("set_tax_salary", {"annual_salary": "1200000"}, ctx)
    assert done.ok and done.data is not None and "you entered" in done.data["summary"]
    done = await registry.invoke(
        "add_tax_deduction", {"section": "80C", "label": "PPF", "amount": "150000"}, ctx
    )
    assert done.ok and done.data is not None
    assert done.data["summary"].startswith("80C: ₹1,50,000 of ₹1,50,000 used, ₹0 left")
