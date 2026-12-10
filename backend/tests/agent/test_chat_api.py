"""Chat HTTP API: SSE stream, HITL resume, thread lock, admin time-travel (scripted LLM)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from tests.agent.fakes import ScriptedGateway, last_tool_output, text, tool_call

pytestmark = pytest.mark.integration


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def scripted(app: Any) -> Iterator[ScriptedGateway]:
    real, memory = app.state.gateway, app.state.memory
    gw = ScriptedGateway({})
    app.state.gateway = gw
    app.state.memory = None  # the store holds the real gateway (embeddings)
    app.state.semantic_cache.enabled = False
    yield gw
    app.state.gateway, app.state.memory = real, memory
    app.state.semantic_cache.enabled = True


async def _login_asha(client: httpx.AsyncClient) -> dict[str, str]:
    r = await client.post(
        "/auth/login", json={"email": "asha@finpilot.dev", "password": "finpilot-demo-1"}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_chat_stream_hitl_and_history(
    client: httpx.AsyncClient, scripted: ScriptedGateway, seeded: dict[str, uuid.UUID]
) -> None:
    auth = await _login_asha(client)
    scripted.script = {
        "supervisor": [
            {
                "route": "analyst",
                "multi_step": False,
                "standalone_question": "Spend by category last month",
            },
            {
                "route": "categorizer",
                "multi_step": False,
                "standalone_question": "Add 120 rupees chai",
            },
        ],
        "analyst": [
            tool_call("get_spending_summary", period="last_month"),
            lambda m: f"Total spend was ₹{last_tool_output(m)['total']}.",
        ],
        "categorizer": [
            tool_call("add_transaction", amount="120", description="Chai", posted_at="2026-12-09"),
            text("I've proposed adding Chai for ₹120.00; please confirm."),
        ],
    }
    thread = (await client.post("/threads", json={}, headers=auth)).json()
    tid = thread["id"]

    r = await client.post(
        f"/chat/{tid}/stream", json={"message": "Spend by category last month"}, headers=auth
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    kinds = [k for k, _ in events]
    assert kinds[-1] == "done" and "tool_result" in kinds and "token" in kinds
    assert dict(events)["done"]["grounded"]

    r = await client.post(
        f"/chat/{tid}/stream", json={"message": "Add 120 rupees chai"}, headers=auth
    )
    interrupt = next(d for k, d in parse_sse(r.text) if k == "interrupt")
    detail = (await client.get(f"/threads/{tid}", headers=auth)).json()
    assert detail["pending_action"]["proposal_id"] == interrupt["proposal_id"]
    assert len(detail["messages"]) == 4
    assert detail["title"] == "Spend by category last month"

    r = await client.post(
        f"/threads/{tid}/resume",
        json={"proposal_id": interrupt["proposal_id"], "decision": "reject"},
        headers=auth,
    )
    tokens = "".join(d["text"] for k, d in parse_sse(r.text) if k == "token")
    assert tokens.strip() == "Okay, I won't make that change."
    assert (await client.get(f"/threads/{tid}", headers=auth)).json()["pending_action"] is None

    history = await client.get(f"/admin/threads/{tid}/history", headers=auth)
    assert history.status_code == 200
    checkpoints = history.json()
    assert len(checkpoints) > 5 and checkpoints[0]["answer"] == "Okay, I won't make that change."
    first_turn = next(c for c in checkpoints if c["next"] == ["supervisor"])
    scripted.script = {
        "supervisor": [{"route": "smalltalk", "multi_step": False, "standalone_question": "hi"}],
        "assistant": [text("Replayed hello.")],
    }
    r = await client.post(
        f"/admin/threads/{tid}/replay",
        json={"checkpoint_id": first_turn["checkpoint_id"]},
        headers=auth,
    )
    replayed = parse_sse(r.text)
    assert replayed[0] == (
        "node_start",
        {"node": "replay", "checkpoint_id": first_turn["checkpoint_id"]},
    )
    assert "Replayed hello." in "".join(d["text"] for k, d in replayed if k == "token")

    assert (await client.delete(f"/threads/{tid}", headers=auth)).status_code == 204
    assert (await client.get(f"/threads/{tid}", headers=auth)).status_code == 404


async def test_thread_isolation_lock_and_admin_guard(
    client: httpx.AsyncClient, app: Any, auth: dict[str, str], scripted: ScriptedGateway
) -> None:
    tid = (await client.post("/threads", json={"title": "mine"}, headers=auth)).json()["id"]
    from tests.conftest import register_and_login

    other = await register_and_login(client, "mallory")
    stolen = await client.post(
        f"/chat/{tid}/stream",
        json={"message": "hi"},
        headers={"Authorization": other["Authorization"]},
    )
    assert stolen.status_code == 404
    assert (
        await client.get(f"/threads/{tid}", headers={"Authorization": other["Authorization"]})
    ).status_code == 404
    listed = await client.get("/threads", headers=auth)
    assert [t["id"] for t in listed.json()] == [tid]

    await app.state.redis.set(f"fp:lock:thread:{tid}", "1", ex=30)
    busy = await client.post(f"/chat/{tid}/stream", json={"message": "hi"}, headers=auth)
    assert busy.status_code == 409
    await app.state.redis.delete(f"fp:lock:thread:{tid}")

    forbidden = await client.get(f"/admin/threads/{tid}/history", headers=auth)
    assert forbidden.status_code == 403
    nothing = await client.post(
        f"/threads/{tid}/resume", json={"decision": "approve"}, headers=auth
    )
    assert parse_sse(nothing.text)[0][1]["code"] == "nothing_to_resume"
