"""Family view (ADR-0026): sharing by email, RLS on the shares, and the combined summary."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.settings import Settings
from app.db.session import Database
from app.repositories.users import UserRepository
from app.tools import ToolContext, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


async def test_asha_sees_rohan_and_rohan_sees_only_himself(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    reg = default_registry()
    asha = await reg.invoke("family_overview", {}, ToolContext(user_id=seeded["asha"], db=db))
    assert asha.ok and asha.data is not None
    members = asha.data["members"]
    assert [m["is_me"] for m in members] == [True, False]
    total = sum(Decimal(m["net_worth"]) for m in members)
    assert Decimal(asha.data["combined"]["net_worth"]) == total
    assert asha.data["headline"].startswith("Family net worth: ")
    assert "share_id" not in members[1]

    rohan = await reg.invoke("family_overview", {}, ToolContext(user_id=seeded["rohan"], db=db))
    assert rohan.ok and rohan.data is not None
    assert [m["is_me"] for m in rohan.data["members"]] == [True]  # Asha doesn't share back
    assert rohan.data["headline"].startswith("No family member shares")
    # Rohan's figures are the same whoever reads them
    assert rohan.data["members"][0]["net_worth"] == members[1]["net_worth"]


async def _as(settings: Settings, user: uuid.UUID, sql: str, **params: object) -> object:
    engine = create_async_engine(str(settings.database_url))
    try:
        async with engine.connect() as conn, conn.begin():
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user)})
            return (await conn.execute(text(sql), params)).scalar()
    finally:
        await engine.dispose()


async def test_rls_on_shares(settings: Settings, seeded: dict[str, uuid.UUID]) -> None:
    asha, rohan = seeded["asha"], seeded["rohan"]
    count = "SELECT count(*) FROM family_shares"
    assert await _as(settings, asha, count) == 1 and await _as(settings, rohan, count) == 1
    assert await _as(settings, uuid.uuid4(), count) == 0  # a stranger sees none
    # nobody can create a share in someone else's name
    with pytest.raises(DBAPIError, match="row-level security"):
        await _as(settings, asha, "INSERT INTO family_shares (id, owner_id, viewer_id) "
                  "VALUES (gen_random_uuid(), :o, :v)", o=str(rohan), v=str(asha))  # fmt: skip
    # sharing doesn't open the data tables: Asha still sees none of Rohan's rows
    rows = "SELECT count(*) FROM transactions WHERE user_id = :o"
    assert await _as(settings, asha, rows, o=str(rohan)) == 0


async def test_api_share_and_remove(client: httpx.AsyncClient, db: Database) -> None:
    a = await register_and_login(client, "parent")
    b = await register_and_login(client, "child")
    ha, hb = {"Authorization": a["Authorization"]}, {"Authorization": b["Authorization"]}

    body = (await client.get("/family", headers=hb)).json()
    assert len(body["members"]) == 1 and body["shared_with_me"] == [] and body["notes"]

    r = await client.post("/family/shares", headers=ha, json={"email": b["email"].upper()})
    assert r.status_code == 201, r.text
    assert [s["email"] for s in r.json()["i_share_with"]] == [b["email"]]
    for bad, code in (({"email": b["email"]}, 409), ({"email": a["email"]}, 422),
                      ({"email": "nobody@example.com"}, 404), ({"email": "x"}, 422)):  # fmt: skip
        r = await client.post("/family/shares", headers=ha, json=bad)
        assert r.status_code == code, (bad, r.text)

    async with db.session() as s:
        viewer = await UserRepository(s).by_email(b["email"])
    assert viewer is not None
    async with db.session(viewer.id) as s:  # the runner reads it under the viewer's context
        before = await UserRepository(s).cache_version(viewer.id)
    assert "|" in before
    view = (await client.get("/family", headers=hb)).json()
    assert [m["is_me"] for m in view["members"]] == [True, False]
    (share,) = view["shared_with_me"]
    assert view["members"][1]["share_id"] == share["id"]

    # the viewer can remove it too; after that the summary and the cache key change
    r = await client.delete(f"/family/shares/{share['id']}", headers=hb)
    assert r.status_code == 200 and len(r.json()["members"]) == 1
    assert (await client.delete(f"/family/shares/{share['id']}", headers=hb)).status_code == 404
    async with db.session(viewer.id) as s:
        assert await UserRepository(s).cache_version(viewer.id) != before
    assert (await client.get("/family")).status_code == 401
