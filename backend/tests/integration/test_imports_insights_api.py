from __future__ import annotations

from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.integration
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "csv"


@pytest.fixture
def no_llm(app: object) -> None:
    """Imports in tests run rules-only (no model server needed)."""
    app.state.gateway = None  # type: ignore[attr-defined]


async def test_csv_import_is_idempotent(
    client: httpx.AsyncClient, auth: dict[str, str], no_llm: None
) -> None:
    acc = (await client.post("/accounts", json={"name": "HDFC"}, headers=auth)).json()["id"]
    files = {"file": ("hdfc.csv", (FIX / "hdfc_sample.csv").read_bytes(), "text/csv")}
    r = await client.post("/imports/csv", data={"account_id": acc}, files=files, headers=auth)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mapper"] == "hdfc"
    assert body["rows_imported"] == 6
    assert body["rows_invalid"] == 1
    assert body["categorized"]["rule"] >= 3  # salary, rent, swiggy x2

    again = await client.post("/imports/csv", data={"account_id": acc}, files=files, headers=auth)
    assert again.json()["rows_imported"] == 0
    assert again.json()["rows_duplicate"] == 6

    txns = (await client.get("/transactions?limit=100", headers=auth)).json()
    assert txns["total"] == 6
    by_merchant = {t["merchant_norm"]: t for t in txns["items"]}
    assert by_merchant["nobroker rent"]["category_name"] == "Rent"
    assert by_merchant["nobroker rent"]["category_source"] == "rule"


async def test_bad_csv_rejected(
    client: httpx.AsyncClient, auth: dict[str, str], no_llm: None
) -> None:
    acc = (await client.post("/accounts", json={"name": "X"}, headers=auth)).json()["id"]
    r = await client.post(
        "/imports/csv",
        data={"account_id": acc},
        files={"file": ("x.csv", b"foo,bar\n1,2\n", "text/csv")},
        headers=auth,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unsupported_csv"


async def _seeded_headers(client: httpx.AsyncClient, settings: object) -> dict[str, str]:
    from datetime import date

    from sqlalchemy import text

    from app.db.session import Database
    from app.scripts.seed import seed_persona
    from app.scripts.synthetic import DEMO_PASSWORD, PERSONAS

    db = Database(settings)  # type: ignore[arg-type]
    try:
        async with db.session() as s:
            exists = (
                await s.execute(
                    text("SELECT 1 FROM users WHERE email=:e"), {"e": PERSONAS[0].email}
                )
            ).first()
        if not exists:
            await seed_persona(db, PERSONAS[0], date(2026, 11, 30))
    finally:
        await db.dispose()
    r = await client.post(
        "/auth/login", json={"email": PERSONAS[0].email, "password": DEMO_PASSWORD}
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_insights_on_seeded_data(client: httpx.AsyncClient, settings: object) -> None:
    h = await _seeded_headers(client, settings)
    summary = (
        await client.get("/insights/summary?start=2026-10-01&end=2026-10-31", headers=h)
    ).json()
    assert summary["groups"][0]["key"] in ("Travel", "Shopping", "Rent")
    assert float(summary["total"]) > 100000

    cmp = (
        await client.get(
            "/insights/compare?a_start=2026-09-01&a_end=2026-09-30&b_start=2026-10-01&b_end=2026-10-31",
            headers=h,
        )
    ).json()
    assert float(cmp["delta"]) > 0
    assert cmp["groups"][0]["key"] == "Travel"

    explain = (await client.get("/insights/explain-month?month=2026-10-01", headers=h)).json()
    assert explain["category_deltas"][0]["key"] == "Travel"
    largest = [t["amount"] for t in explain["largest_transactions"]]
    assert largest[0] == "-28000.00"  # rent
    assert "-18420.00" in largest  # Goa flights

    subs = (await client.get("/insights/subscriptions", headers=h)).json()
    netflix = next(s for s in subs["subscriptions"] if s["merchant"] == "netflix")
    assert netflix["amount"] == "799.00"
    assert netflix["price_changes"][0]["old_amount"] == "649.00"

    anomalies = (await client.get("/insights/anomalies", headers=h)).json()["anomalies"]
    kinds = {(a["kind"], a["merchant"]) for a in anomalies}
    assert ("duplicate", "swiggy") in kinds
    assert ("unusual_merchant_amount", "bescom electricity") in kinds

    fc = (await client.get("/insights/forecast", headers=h)).json()
    assert fc["method"] == "pace+holt"
    assert float(fc["projected_total"]) >= float(fc["spent_to_date"])
