from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


async def test_register_login_me(client: httpx.AsyncClient) -> None:
    u = await register_and_login(client, "bob")
    r = await client.get("/auth/me", headers={"Authorization": u["Authorization"]})
    assert r.status_code == 200
    assert r.json()["email"] == u["email"]
    assert "password_hash" not in r.json()


async def test_duplicate_email_conflict(client: httpx.AsyncClient) -> None:
    u = await register_and_login(client, "dup")
    r = await client.post(
        "/auth/register",
        json={"email": u["email"].upper(), "password": "another-password", "display_name": "x"},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "email_taken"


async def test_bad_password(client: httpx.AsyncClient) -> None:
    u = await register_and_login(client, "pw")
    r = await client.post("/auth/login", json={"email": u["email"], "password": "nope-nope"})
    assert r.status_code == 401
    r = await client.post("/auth/login", json={"email": "ghost@example.com", "password": "x" * 12})
    assert r.status_code == 401


async def test_short_password_rejected(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/auth/register", json={"email": "s@example.com", "password": "short", "display_name": "s"}
    )
    assert r.status_code == 422


async def test_missing_and_invalid_token(client: httpx.AsyncClient) -> None:
    assert (await client.get("/auth/me")).status_code == 401
    r = await client.get("/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


async def test_refresh_rotation_and_reuse_detection(client: httpx.AsyncClient) -> None:
    u = await register_and_login(client, "rot")
    r1 = await client.post("/auth/refresh", json={"refresh_token": u["refresh"]})
    assert r1.status_code == 200
    new_refresh = r1.json()["refresh_token"]
    assert new_refresh != u["refresh"]

    # Reusing the rotated token revokes the whole family...
    reuse = await client.post("/auth/refresh", json={"refresh_token": u["refresh"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "token_reused"
    # ...so the newest token is dead too.
    dead = await client.post("/auth/refresh", json={"refresh_token": new_refresh})
    assert dead.status_code == 401


async def test_logout_revokes_refresh(client: httpx.AsyncClient) -> None:
    u = await register_and_login(client, "out")
    assert (
        await client.post("/auth/logout", json={"refresh_token": u["refresh"]})
    ).status_code == 204
    r = await client.post("/auth/refresh", json={"refresh_token": u["refresh"]})
    assert r.status_code == 401


async def test_api_token_lifecycle(client: httpx.AsyncClient, auth: dict[str, str]) -> None:
    r = await client.post("/auth/api-tokens", json={"name": "claude-desktop"}, headers=auth)
    assert r.status_code == 201
    raw = r.json()["token"]
    assert raw.startswith("fp_")
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {raw}"})
    assert me.status_code == 200
    listed = await client.get("/auth/api-tokens", headers=auth)
    assert [t["name"] for t in listed.json()] == ["claude-desktop"]
    assert "token" not in listed.json()[0]
    token_id = r.json()["id"]
    assert (await client.delete(f"/auth/api-tokens/{token_id}", headers=auth)).status_code == 204
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {raw}"})
    assert me.status_code == 401


async def test_health(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    r = await client.get("/readyz")
    assert r.status_code == 200
    assert r.json()["checks"] == {"postgres": "ok", "redis": "ok"}
    metrics = await client.get("/metrics")
    assert "finpilot_http_requests_total" in metrics.text


async def test_metrics_token(
    client: httpx.AsyncClient, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pydantic import SecretStr

    monkeypatch.setattr(app.state.settings, "metrics_token", SecretStr("m-secret"))
    assert (await client.get("/metrics")).status_code == 401
    wrong = await client.get("/metrics", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401
    ok = await client.get("/metrics", headers={"Authorization": "Bearer m-secret"})
    assert ok.status_code == 200 and "finpilot_http_requests_total" in ok.text
