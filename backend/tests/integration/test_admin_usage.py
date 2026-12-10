from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.db.session import Database
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


async def _user_id(db: Database, email: str) -> uuid.UUID:
    async with db.session() as s:
        uid: uuid.UUID = (
            await s.execute(text("SELECT id FROM users WHERE email=:e"), {"e": email})
        ).scalar_one()
        return uid


async def _log_call(db: Database, user_id: uuid.UUID, **kw: Any) -> None:
    row = {
        "task": "analysis",
        "agent": "analyst",
        "model": "ollama_chat/qwen2.5:7b-instruct",
        "pt": 100,
        "ct": 20,
        "lat": 1500.0,
        "ok": True,
        "hit": False,
        "err": None,
        **kw,
    }
    async with db.session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO llm_calls (id, user_id, task, agent, model, prompt_tokens, "
                "completion_tokens, cost_usd, latency_ms, cache_hit, success, error) VALUES "
                "(gen_random_uuid(), :uid, :task, :agent, :model, :pt, :ct, 0, :lat, :hit, "
                ":ok, :err)"
            ),
            {"uid": user_id, **row},
        )


async def test_usage_is_admin_only_and_aggregates_all_users(
    client: httpx.AsyncClient, app: Any
) -> None:
    db: Database = app.state.db
    admin = await register_and_login(client, "admin")
    alice = await register_and_login(client, "alice")
    admin_id = await _user_id(db, admin["email"])
    alice_id = await _user_id(db, alice["email"])
    async with db.session() as s:
        await s.execute(text("UPDATE users SET is_admin = true WHERE id = :u"), {"u": admin_id})

    tag = uuid.uuid4().hex[:8]
    await _log_call(db, alice_id, agent=f"a-{tag}")
    await _log_call(db, alice_id, agent=f"a-{tag}", hit=True, lat=5.0)
    await _log_call(db, admin_id, agent=f"b-{tag}", ok=False, err="Timeout", task="router")

    forbidden = await client.get("/admin/usage", headers={"Authorization": alice["Authorization"]})
    assert forbidden.status_code == 403

    r = await client.get("/admin/usage?days=7", headers={"Authorization": admin["Authorization"]})
    assert r.status_code == 200, r.text
    body = r.json()
    agents = {row["key"]: row for row in body["by_agent"]}
    assert agents[f"a-{tag}"]["calls"] == 2  # another user's calls are visible to the admin
    assert agents[f"a-{tag}"]["cache_hits"] == 1
    assert agents[f"b-{tag}"]["errors"] == 1
    assert body["totals"]["calls"] >= 3 and body["by_day"]
    assert any(e["error"] == "Timeout" for e in body["recent_errors"])


async def test_non_admin_still_sees_only_own_calls(client: httpx.AsyncClient, app: Any) -> None:
    db: Database = app.state.db
    bob = await register_and_login(client, "bob")
    carol = await register_and_login(client, "carol")
    bob_id = await _user_id(db, bob["email"])
    carol_id = await _user_id(db, carol["email"])
    await _log_call(db, carol_id)
    async with db.session(bob_id) as s:
        n = (
            await s.execute(
                text("SELECT count(*) FROM llm_calls WHERE user_id = :c"), {"c": carol_id}
            )
        ).scalar_one()
    assert n == 0
