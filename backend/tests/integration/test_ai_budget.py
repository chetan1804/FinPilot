"""The per-user daily AI cap (AI_DAILY_BUDGET_USD) that makes open sign-up safe in production."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.db.models import LlmCall
from tests.conftest import register_and_login


async def _spend(app: Any, user_id: uuid.UUID, usd: str, at: datetime | None = None) -> None:
    async with app.state.db.session(user_id) as s:
        call = LlmCall(user_id=user_id, task="analysis", model="test", cost_usd=Decimal(usd))
        if at is not None:
            call.created_at = at
        s.add(call)


async def test_daily_ai_cap(
    client: httpx.AsyncClient, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    who = await register_and_login(client, "spender")
    h = {"Authorization": who["Authorization"]}
    user_id = uuid.UUID((await client.get("/auth/me", headers=h)).json()["id"])
    thread = (await client.post("/threads", json={}, headers=h)).json()["id"]
    receipt = {"file": ("r.txt", b"not an image", "text/plain")}

    # yesterday's spending and another user's spending don't count toward today's cap
    await _spend(app, user_id, "5", at=datetime.now(UTC) - timedelta(days=1, hours=1))
    other = await register_and_login(client, "other")
    other_h = {"Authorization": other["Authorization"]}
    other_id = uuid.UUID((await client.get("/auth/me", headers=other_h)).json()["id"])
    await _spend(app, other_id, "5")
    await _spend(app, user_id, "0.20")

    monkeypatch.setattr(app.state.settings, "ai_daily_budget_usd", Decimal("0.25"))
    # under the cap: the receipt request gets past the budget to its own validation (422)
    r = await client.post("/documents/receipts", files=receipt, headers=h)
    assert r.status_code == 422, r.text

    await _spend(app, user_id, "0.06")  # today: 0.26 >= 0.25
    r = await client.post(f"/chat/{thread}/stream", json={"message": "hi"}, headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "daily_ai_limit"
    assert "resets at midnight UTC" in r.json()["error"]["message"]
    r = await client.post("/documents/receipts", files=receipt, headers=h)
    assert r.status_code == 429
    # the rest of the app still works
    assert (await client.get("/transactions", headers=h)).status_code == 200

    # no cap configured: nothing is refused for cost
    monkeypatch.setattr(app.state.settings, "ai_daily_budget_usd", None)
    r = await client.post("/documents/receipts", files=receipt, headers=h)
    assert r.status_code == 422
