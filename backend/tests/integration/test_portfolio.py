"""Mutual fund portfolio (ADR-0017): import, valuation, API, tools and RLS, on Postgres.

Seeded demo users carry a synthetic portfolio valued at 2026-11-30 (FINPILOT_TODAY 2026-12-10).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.settings import Settings
from app.db.session import Database
from app.ingest.mf import AmfiNav
from app.services.portfolio import NavRefreshService
from app.tools import ToolContext, ToolRegistry, default_registry
from tests.conftest import register_and_login
from tests.pdf_util import CAS_LINES, text_pdf

pytestmark = pytest.mark.integration

CSV = (
    b"date,isin,scheme_name,folio,type,amount,units,nav,category\n"
    b"2025-01-06,INF000ITEST1,Itest Flexi Cap Fund - Direct Plan - Growth,F1,sip,5000,100,50,"
    b"Equity Scheme - Flexi Cap Fund\n"
    b"2025-02-05,INF000ITEST1,Itest Flexi Cap Fund - Direct Plan - Growth,F1,sip,5000,90.9091,55,\n"
    b"2025-03-05,INF000ITEST1,Itest Flexi Cap Fund - Direct Plan - Growth,F1,sip,5000,83.3333,60,\n"
    b"2025-06-10,INF000ITEST2,Itest Liquid Fund - Direct Plan - Growth,F2,purchase,20000,10,2000,"
    b"Debt Scheme - Liquid Fund\n"
    b"2025-09-10,INF000ITEST2,Itest Liquid Fund - Direct Plan - Growth,F2,redemption,10500,5,"
    b"2100,\n"
)


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture(scope="module")
def registry() -> ToolRegistry:
    return default_registry()


async def _import(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    data: bytes,
    name: str = "mf.csv",
    password: str | None = None,
) -> httpx.Response:
    form = {"password": password} if password else None
    return await client.post(
        "/portfolio/import", headers=headers, files={"file": (name, data)}, data=form
    )


async def test_csv_import_is_idempotent_and_valued(
    client: httpx.AsyncClient, auth: dict[str, str]
) -> None:
    r = await _import(client, auth, CSV)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "csv" and body["rows_imported"] == 5 and body["schemes_added"] == 2
    again = (await _import(client, auth, CSV)).json()
    assert again["rows_imported"] == 0 and again["rows_duplicate"] == 5

    p = (await client.get("/portfolio", headers=auth)).json()
    assert p["holdings_count"] == 2
    flexi = next(h for h in p["holdings"] if h["isin"] == "INF000ITEST1")
    # valued at the latest NAV stored for it: the last transaction's NAV (60)
    assert Decimal(flexi["units"]) == Decimal("274.242")
    assert Decimal(flexi["current_value"]) == 16455
    assert Decimal(flexi["invested"]) == 15000
    assert flexi["asset_class"] == "equity" and flexi["plan"] == "direct"
    assert flexi["sip"]["amount"] == "5000" and flexi["sip"]["instalments"] == 3
    assert flexi["sip"]["active"] is False  # last instalment in March 2025
    liquid = next(h for h in p["holdings"] if h["isin"] == "INF000ITEST2")
    assert liquid["asset_class"] == "debt"
    assert Decimal(liquid["realised_gain"]) == 500  # sold 5 units bought at 2000 for 10500
    assert Decimal(liquid["current_value"]) == 10500
    assert Decimal(p["realised_gain"]) == 500
    assert Decimal(p["current_value"]) == 16455 + 10500
    assert {a["key"] for a in p["allocation_by_asset"]} == {"equity", "debt"}
    assert p["xirr_pct"] is not None


async def test_cas_pdf_import_and_password_errors(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "cas")
    headers = {"Authorization": who["Authorization"]}
    pdf = text_pdf(CAS_LINES, password="pan-dob")
    r = await _import(client, headers, pdf, "cas.pdf")
    assert r.status_code == 422 and r.json()["error"]["code"] == "cas_password"
    r = await _import(client, headers, pdf, "cas.pdf", password="nope")
    assert r.status_code == 422 and r.json()["error"]["code"] == "cas_password"
    r = await _import(client, headers, pdf, "cas.pdf", password="pan-dob")
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "cas" and r.json()["rows_imported"] == 5

    p = (await client.get("/portfolio", headers=headers)).json()
    flexi = next(h for h in p["holdings"] if h["isin"] == "INF000TEST01")
    # the closing NAV the statement reports (60 on 30-Nov-2026) values the holding
    assert flexi["nav_date"] == "2026-11-30" and Decimal(flexi["nav"]) == 60
    assert flexi["folios"] == ["1234567 / 89"]
    assert p["as_of"] == "2026-11-30" and p["stale_navs"] == []

    detail = (await client.get("/portfolio/holdings/inf000test01", headers=headers)).json()
    assert len(detail["transactions"]) == 4
    assert detail["transactions"][0]["txn_type"] == "redemption"  # newest first
    assert detail["history"][-1]["month"] == "2026-11"


async def test_bad_uploads(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    r = await _import(client, auth, b"hello,world\n1,2\n")
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_statement"
    r = await _import(client, auth, b"not a pdf", "cas.pdf")
    assert r.status_code == 422
    r = await _import(client, auth, b"")
    assert r.status_code == 422
    r = await client.get("/portfolio/holdings/INF000NOPE00", headers=auth)
    assert r.status_code == 404


async def test_template_and_empty_portfolio(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "empty")
    headers = {"Authorization": who["Authorization"]}
    t = await client.get("/portfolio/template.csv", headers=headers)
    assert t.status_code == 200 and t.text.startswith("date,isin,scheme_name")
    p = (await client.get("/portfolio", headers=headers)).json()
    assert p["holdings_count"] == 0 and p["xirr_pct"] is None and p["as_of"] is None
    assert (await client.get("/portfolio/history", headers=headers)).json() == {"points": []}
    assert (await client.get("/portfolio")).status_code == 401


async def test_seeded_demo_portfolio(
    client: httpx.AsyncClient, seeded: dict[str, uuid.UUID]
) -> None:
    r = await client.post(
        "/auth/login", json={"email": "asha@finpilot.dev", "password": "finpilot-demo-1"}
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    p = (await client.get("/portfolio", headers=headers)).json()
    assert p["as_of"] == "2026-11-30"
    assert p["holdings_count"] == 6
    assert Decimal(p["current_value"]) == 802925
    assert Decimal(p["invested"]) == 650155
    assert Decimal(p["xirr_pct"]) == Decimal("13.60")
    assert Decimal(p["monthly_sip_total"]) == 15000  # matches the monthly SIP bank debit
    assert len([s for s in p["sips"] if s["active"]]) == 4
    assert p["allocation_by_asset"][0]["key"] == "equity"
    assert p["day_change"] is not None

    h = (await client.get("/portfolio/history", headers=headers)).json()["points"]
    assert len(h) == 37 and h[-1]["month"] == "2026-11"
    assert Decimal(h[-1]["value"]) == pytest.approx(802925, abs=3)


async def test_tools(registry: ToolRegistry, db: Database, seeded: dict[str, uuid.UUID]) -> None:
    asha = ToolContext(user_id=seeded["asha"], db=db)
    r = await registry.invoke("portfolio_summary", {}, asha)
    assert r.ok and r.data is not None
    assert Decimal(r.data["summary"]["current_value"]) == 802925
    assert len(r.data["holdings"]) == 6

    args = {"sort_by": "xirr", "order": "asc", "limit": 2}
    r = await registry.invoke("list_holdings", args, asha)
    assert r.ok and r.data is not None
    xirrs = [Decimal(h["xirr_pct"]) for h in r.data["holdings"]]
    assert xirrs == sorted(xirrs) and r.data["total_holdings"] == 6

    r = await registry.invoke("list_holdings", {"asset_class": "debt"}, asha)
    assert r.ok and r.data is not None and r.data["total_holdings"] == 1

    r = await registry.invoke("holding_details", {"scheme": "small cap"}, asha)
    assert r.ok and r.data is not None
    assert r.data["holding"]["scheme_name"].startswith("Demo Small Cap Fund")
    assert Decimal(r.data["sip"]["amount"]) == 3000
    assert Decimal(r.data["holding"]["realised_gain"]) == 2155

    r = await registry.invoke("holding_details", {"scheme": "demo"}, asha)
    assert not r.ok and r.error is not None and r.error["error"] == "ambiguous_holding"
    r = await registry.invoke("holding_details", {"scheme": "nifty next 50"}, asha)
    assert not r.ok and r.error is not None and r.error["error"] == "holding_not_found"

    rohan = ToolContext(user_id=seeded["rohan"], db=db)
    r = await registry.invoke("list_sips", {}, rohan)
    assert r.ok and r.data is not None and r.data["count"] == 2
    assert Decimal(r.data["monthly_total"]) == 6000
    r = await registry.invoke("list_sips", {"active_only": False}, rohan)
    assert r.ok and r.data is not None and r.data["count"] == 3  # plus the stopped ELSS SIP


async def test_tools_without_holdings(registry: ToolRegistry, db: Database) -> None:
    async with db.session() as s:
        uid = (
            await s.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, display_name, base_currency, "
                    "is_admin, data_version) VALUES (gen_random_uuid(), :e, 'x', 'n', 'INR', "
                    "false, 0) RETURNING id"
                ),
                {"e": f"nofunds-{uuid.uuid4().hex[:8]}@example.com"},
            )
        ).scalar_one()
    ctx = ToolContext(user_id=uid, db=db)
    for tool in ("portfolio_summary", "list_holdings", "list_sips"):
        r = await registry.invoke(tool, {}, ctx)
        assert not r.ok and r.error is not None and r.error["error"] == "no_holdings"


async def test_nav_refresh_updates_known_schemes_only(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    navs = [
        AmfiNav("900001", "INF0DEMO0004", "Demo Short Duration Fund", "Some AMC",
                "Debt Scheme - Short Duration Fund", Decimal("99.5"), date(2026, 12, 11)),
        AmfiNav("900002", "INF999UNKNWN", "Not held", "X", "Equity Scheme - Large Cap Fund",
                Decimal("10"), date(2026, 12, 11)),
    ]  # fmt: skip
    async with db.session() as s:
        result = await NavRefreshService(s).apply(navs)
    assert result == {"schemes": 1, "navs": 1}
    async with db.session() as s:
        row = (
            await s.execute(
                text("SELECT amfi_code, amc FROM mf_schemes WHERE isin = 'INF0DEMO0004'")
            )
        ).one()
        assert tuple(row) == ("900001", "Some AMC")
        assert (
            await s.scalar(text("SELECT count(*) FROM mf_schemes WHERE isin = 'INF999UNKNWN'"))
        ) == 0
        # put the demo data back the way the other tests expect it
        await s.execute(
            text("DELETE FROM mf_navs WHERE isin = 'INF0DEMO0004' AND nav_date = '2026-12-11'")
        )
        await s.execute(
            text(
                "UPDATE mf_schemes SET amfi_code = NULL, amc = 'Demo AMC (synthetic)' "
                "WHERE isin = 'INF0DEMO0004'"
            )
        )


async def test_rls_isolates_fund_transactions(
    settings: Settings, seeded: dict[str, uuid.UUID]
) -> None:
    engine = create_async_engine(str(settings.database_url))
    try:
        async with engine.connect() as conn, conn.begin():
            assert (await conn.scalar(text("SELECT count(*) FROM mf_transactions"))) == 0
        async with engine.connect() as conn, conn.begin():
            await conn.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(seeded["asha"])}
            )
            own = await conn.scalar(text("SELECT count(*) FROM mf_transactions"))
            other = await conn.scalar(
                text("SELECT count(*) FROM mf_transactions WHERE user_id = :u"),
                {"u": str(seeded["rohan"])},
            )
            assert own == 135 and other == 0
            # shared reference data stays readable
            assert (await conn.scalar(text("SELECT count(*) FROM mf_schemes"))) >= 6
    finally:
        await engine.dispose()
