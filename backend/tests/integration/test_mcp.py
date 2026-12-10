"""finpilot-mcp: auth, scopes, RLS and the propose/confirm flow, in-process and over real stdio."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from app.core.settings import Settings
from app.mcp.server import CONFIRM_TOOL, FinPilotMCP, Principal
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


async def _token(client: httpx.AsyncClient, user: dict[str, str], scopes: list[str]) -> str:
    r = await client.post(
        "/auth/api-tokens",
        json={"name": "mcp", "scopes": scopes},
        headers={"Authorization": user["Authorization"]},
    )
    assert r.status_code == 201, r.text
    token: str = r.json()["token"]
    return token


class _Ctx:
    """Stand-in for ServerRequestContext: only .request is read."""

    def __init__(self, headers: dict[str, str] | None = None) -> None:
        self.request = type("Req", (), {"headers": headers})() if headers is not None else None


def _mcp(app: Any, settings: Settings, token: str | None = None) -> FinPilotMCP:
    return FinPilotMCP(settings, app.state.db, None, env_token=token)


async def _who(mcp: FinPilotMCP, token: str) -> Principal:
    return await mcp.principal(_Ctx({"authorization": f"Bearer {token}"}))  # type: ignore[arg-type]


BACKEND = Path(__file__).resolve().parents[2]


def _text(result: Any) -> str:
    return str(getattr(result.content[0], "text", ""))


def _data(result: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(_text(result))
    return data


def _sc(result: Any) -> dict[str, Any]:
    assert not result.is_error, _text(result)
    sc: dict[str, Any] = result.structured_content or {}
    return sc


async def test_tools_mirror_the_registry(app: Any, settings: Settings) -> None:
    tools = {t.name: t for t in _mcp(app, settings).tools()}
    assert {"get_spending_summary", "run_safe_sql", "add_transaction", CONFIRM_TOOL} <= set(tools)
    read, write = tools["get_spending_summary"].annotations, tools["add_transaction"].annotations
    assert read is not None and read.read_only_hint is True
    assert write is not None and write.read_only_hint is False
    assert "proposal_id" in (tools["add_transaction"].description or "")


async def test_auth_rejects_missing_or_bad_tokens(app: Any, settings: Settings) -> None:
    mcp = _mcp(app, settings)
    for headers in ({}, {"authorization": "Bearer nope"}, {"authorization": "Bearer fp_unknown"}):
        result = await mcp.call_tool(
            _Ctx(headers),  # type: ignore[arg-type]
            type("P", (), {"name": "list_categories", "arguments": {}})(),
        )
        assert result.is_error and _data(result)["error"] in {"unauthorized", "invalid_token"}
    # stdio without FINPILOT_API_TOKEN
    result = await mcp.call_tool(
        _Ctx(None),  # type: ignore[arg-type]
        type("P", (), {"name": "list_categories", "arguments": {}})(),
    )
    assert result.is_error


async def test_write_needs_proposal_then_confirm_and_is_single_use(
    client: httpx.AsyncClient, app: Any, settings: Settings
) -> None:
    alice = await register_and_login(client, "mcpalice")
    mallory = await register_and_login(client, "mcpmallory")
    mcp = _mcp(app, settings)
    who = await _who(mcp, await _token(client, alice, ["read", "write"]))
    other = await _who(mcp, await _token(client, mallory, ["read", "write"]))

    proposed = await mcp.dispatch(
        who, "set_goal", {"name": "Bike", "target_amount": 90000, "target_date": "2027-06-30"}
    )
    assert not proposed.is_error, _text(proposed)
    pid = _sc(proposed)["proposal_id"]
    goals = await client.get("/goals", headers={"Authorization": alice["Authorization"]})
    assert goals.json() == []  # nothing written yet

    stolen = await mcp.dispatch(other, CONFIRM_TOOL, {"proposal_id": pid})
    assert stolen.is_error and _data(stolen)["error"] == "not_found"  # bound to its user

    done = await mcp.dispatch(who, CONFIRM_TOOL, {"proposal_id": pid})
    assert not done.is_error, _text(done)
    goals = await client.get("/goals", headers={"Authorization": alice["Authorization"]})
    assert [g["name"] for g in goals.json()] == ["Bike"]

    again = await mcp.dispatch(who, CONFIRM_TOOL, {"proposal_id": pid})
    assert again.is_error  # single use

    # RLS: mallory's read tools never see alice's goal
    mine = await client.get("/goals", headers={"Authorization": mallory["Authorization"]})
    assert mine.json() == []


async def test_scopes_are_enforced(client: httpx.AsyncClient, app: Any, settings: Settings) -> None:
    bob = await register_and_login(client, "mcpbob")
    mcp = _mcp(app, settings)
    reader = await _who(mcp, await _token(client, bob, ["read"]))
    denied = await mcp.dispatch(reader, "set_goal", {"name": "x", "target_amount": 10})
    assert denied.is_error and _data(denied)["error"] == "forbidden"
    ok = await mcp.dispatch(reader, "list_categories", {})
    assert _sc(ok)

    writer_only = await _who(mcp, await _token(client, bob, ["write"]))
    denied = await mcp.dispatch(writer_only, "list_categories", {})
    assert denied.is_error and _data(denied)["error"] == "forbidden"


async def test_invalid_arguments_come_back_as_tool_errors(
    client: httpx.AsyncClient, app: Any, settings: Settings
) -> None:
    carol = await register_and_login(client, "mcpcarol")
    mcp = _mcp(app, settings)
    who = await _who(mcp, await _token(client, carol, ["read", "write"]))
    bad = await mcp.call_tool(
        _Ctx(None),  # type: ignore[arg-type]
        type("P", (), {"name": "nope", "arguments": {}})(),
    )
    assert bad.is_error
    bad = await mcp.dispatch(who, "add_transaction", {"amount": -5})
    assert bad.is_error and _data(bad)["error"] == "invalid_arguments"


async def test_stdio_protocol_end_to_end(client: httpx.AsyncClient, settings: Settings) -> None:
    """Spawn `python -m app.mcp.server` as Claude Desktop would and speak MCP to it."""
    dave = await register_and_login(client, "mcpdave")
    token = await _token(client, dave, ["read", "write"])
    env = {
        **os.environ,
        "FINPILOT_API_TOKEN": token,
        "DATABASE_URL": str(settings.database_url),
        "DATABASE_READONLY_URL": str(settings.database_readonly_url),
        "DATABASE_ADMIN_URL": str(settings.database_admin_url),
        "REDIS_URL": str(settings.redis_url),
        "JWT_SECRET": settings.jwt_secret.get_secret_value(),
        "RERANK_PROVIDER": "none",
        "LOG_LEVEL": "WARNING",
    }
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.server"],
        env=env,
        cwd=str(BACKEND),
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        init = await session.initialize()
        assert init.server_info.name == "finpilot-mcp"
        names = {t.name for t in (await session.list_tools()).tools}
        assert {"list_categories", "set_goal", CONFIRM_TOOL} <= names
        cats = await session.call_tool("list_categories", {})
        assert not cats.is_error and "Groceries" in _text(cats)
        proposal = await session.call_tool("set_goal", {"name": "Trip", "target_amount": 50000})
        assert not proposal.is_error, _text(proposal)
        pid = _sc(proposal)["proposal_id"]
        done = await session.call_tool(CONFIRM_TOOL, {"proposal_id": pid})
        assert not done.is_error, _text(done)
    goals = await client.get("/goals", headers={"Authorization": dave["Authorization"]})
    assert [g["name"] for g in goals.json()] == ["Trip"]
