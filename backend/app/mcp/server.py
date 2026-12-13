"""finpilot-mcp: the finance tools as an MCP server (brief §3.10, ADR 0012).

Same tools, validation, auth and RLS as the agents: every tool comes from the typed
``ToolRegistry``, every call runs under the user that owns the personal API token (``fp_pat_...``,
hashed and revocable), so Postgres RLS scopes the data exactly as for the web app.

Scopes: ``read`` for read tools; ``write`` to propose and confirm changes. Write tools never act
directly: they return a preview and a ``proposal_id``; ``confirm_action`` executes a pending
proposal (10-minute TTL, single use, bound to the token's user). This mirrors the in-app HITL
confirmation, and MCP clients also show each call to the user before it runs.

Transports:
- stdio (Claude Desktop): ``finpilot-mcp`` with ``FINPILOT_API_TOKEN`` in the environment.
- streamable HTTP: ``finpilot-mcp --transport http`` with ``Authorization: Bearer <token>`` on
  every request (checked per request; stateless, so it scales horizontally).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import mcp_types as types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel.server import Server

from app.core.brand import PRODUCT_NAME
from app.core.errors import AuthError
from app.core.logging import configure_logging, get_logger
from app.core.settings import Settings, get_settings
from app.db.session import Database
from app.llm.budget import CallContext
from app.llm.factory import build_gateway
from app.llm.gateway import LLMGateway
from app.services.auth import API_TOKEN_PREFIX, AuthService
from app.tools import ToolContext, ToolError, ToolRegistry, default_registry
from app.tools.base import simplify_schema

log = get_logger(__name__)

PROPOSAL_TTL_S = 600
TOKEN_CACHE_S = 60
CONFIRM_TOOL = "confirm_action"
INSTRUCTIONS = (
    f"{PRODUCT_NAME}: the user's own transactions, budgets, goals and documents (amounts in INR). "
    "Numbers come from deterministic tools: quote them, do not recompute. Write tools return a "
    "preview and a proposal_id; show the preview to the user and call confirm_action only after "
    "they agree. Never give buy/sell advice on specific securities."
)


@dataclass
class Principal:
    user_id: uuid.UUID
    scopes: frozenset[str]


@dataclass
class Proposal:
    user_id: uuid.UUID
    tool: str
    arguments: dict[str, Any]
    expires_at: float


@dataclass
class FinPilotMCP:
    settings: Settings
    db: Database
    gateway: LLMGateway | None
    registry: ToolRegistry = field(default_factory=default_registry)
    services: dict[str, Any] = field(default_factory=dict)
    env_token: str | None = None
    _tokens: dict[str, tuple[Principal, float]] = field(default_factory=dict)
    _proposals: dict[str, Proposal] = field(default_factory=dict)

    # ------------------------------------------------------------------ auth

    def _raw_token(self, ctx: ServerRequestContext[Any]) -> str:
        request = ctx.request
        headers = getattr(request, "headers", None)
        if headers is not None:  # HTTP: per-request bearer token, never the server's env token
            auth = str(headers.get("authorization", ""))
            scheme, _, token = auth.partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise AuthError("missing bearer token")
            return token.strip()
        if not self.env_token:
            raise AuthError("set FINPILOT_API_TOKEN to a personal API token")
        return self.env_token

    async def principal(self, ctx: ServerRequestContext[Any]) -> Principal:
        raw = self._raw_token(ctx)
        if not raw.startswith(API_TOKEN_PREFIX):
            raise AuthError("expected a personal API token (create one at POST /auth/api-tokens)")
        cached = self._tokens.get(raw)
        if cached and cached[1] > time.monotonic():
            return cached[0]
        async with self.db.session() as session:
            token = await AuthService(session, self.settings).resolve_api_token(raw)
            who = Principal(token.user_id, frozenset(token.scopes))
        self._tokens[raw] = (who, time.monotonic() + TOKEN_CACHE_S)
        return who

    # ------------------------------------------------------------------ handlers

    def tools(self) -> list[types.Tool]:
        out = []
        for name in self.registry.names():
            tool = self.registry.get(name)
            write = tool.requires_approval
            out.append(
                types.Tool(
                    name=name,
                    description=tool.description
                    + (
                        " Returns a preview and proposal_id; nothing changes until confirm_action."
                        if write
                        else ""
                    ),
                    input_schema=simplify_schema(tool.args_model.model_json_schema()),
                    annotations=types.ToolAnnotations(
                        read_only_hint=not write, destructive_hint=False, idempotent_hint=not write
                    ),
                )
            )
        out.append(
            types.Tool(
                name=CONFIRM_TOOL,
                description="Execute a change proposed by a write tool, after the user approved "
                "its preview. Single use; proposals expire after 10 minutes.",
                input_schema={
                    "type": "object",
                    "properties": {"proposal_id": {"type": "string"}},
                    "required": ["proposal_id"],
                },
                annotations=types.ToolAnnotations(read_only_hint=False, destructive_hint=False),
            )
        )
        return out

    async def list_tools(
        self, ctx: ServerRequestContext[Any], params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=self.tools())

    def _ctx(self, who: Principal) -> ToolContext:
        return ToolContext(
            who.user_id,
            self.db,
            self.gateway,
            self.services,
            CallContext(user_id=who.user_id, agent="mcp", request_id=uuid.uuid4().hex),
        )

    async def call_tool(
        self, ctx: ServerRequestContext[Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        try:
            who = await self.principal(ctx)
            return await self.dispatch(who, params.name, dict(params.arguments or {}))
        except AuthError as exc:
            return _error("unauthorized", str(exc))
        except ToolError as exc:
            return _error(exc.code, str(exc))

    async def dispatch(
        self, who: Principal, name: str, args: dict[str, Any]
    ) -> types.CallToolResult:
        try:
            return await self._dispatch(who, name, args)
        except ToolError as exc:  # unknown tool, invalid arguments, failed preview
            return _error(exc.code, str(exc))

    async def _dispatch(
        self, who: Principal, name: str, args: dict[str, Any]
    ) -> types.CallToolResult:
        if name == CONFIRM_TOOL:
            return await self._confirm(who, str(args.get("proposal_id", "")))
        tool = self.registry.get(name)
        if tool.requires_approval:
            if "write" not in who.scopes:
                return _error("forbidden", "this token lacks the 'write' scope")
            preview = await self.registry.preview(name, args, self._ctx(who))
            self._gc()
            pid = uuid.uuid4().hex
            self._proposals[pid] = Proposal(
                who.user_id, name, preview.arguments, time.monotonic() + PROPOSAL_TTL_S
            )
            body = {"proposal_id": pid, "summary": preview.summary, "details": preview.details,
                    "expires_in_s": PROPOSAL_TTL_S}  # fmt: skip
            return _ok(body, f"Proposed: {preview.summary}\nproposal_id: {pid}")
        if "read" not in who.scopes:
            return _error("forbidden", "this token lacks the 'read' scope")
        result = await self.registry.invoke(name, args, self._ctx(who))
        if not result.ok:
            err = result.error or {}
            return _error(str(err.get("error", "tool_error")), str(err.get("message", "")), err)
        return _ok(result.data or {})

    async def _confirm(self, who: Principal, pid: str) -> types.CallToolResult:
        if "write" not in who.scopes:
            return _error("forbidden", "this token lacks the 'write' scope")
        self._gc()
        proposal = self._proposals.get(pid)
        if proposal is None or proposal.user_id != who.user_id:
            return _error("not_found", "no pending proposal with that id (expired or used)")
        del self._proposals[pid]  # single use, even if the action fails
        result = await self.registry.invoke(proposal.tool, proposal.arguments, self._ctx(who))
        if not result.ok:
            err = result.error or {}
            return _error(str(err.get("error", "tool_error")), str(err.get("message", "")), err)
        log.info("mcp.action_confirmed", tool=proposal.tool, user_id=str(who.user_id))
        return _ok(result.data or {})

    def _gc(self) -> None:
        now = time.monotonic()
        for pid in [p for p, v in self._proposals.items() if v.expires_at <= now]:
            del self._proposals[pid]

    def server(self) -> Server[Any]:
        return Server(
            "finpilot-mcp",
            version="0.1.0",
            title=PRODUCT_NAME,
            instructions=INSTRUCTIONS,
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
        )


def _ok(data: dict[str, Any], text: str | None = None) -> types.CallToolResult:
    body = text or json.dumps(data, default=str, ensure_ascii=False)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=body)],
        structured_content=json.loads(json.dumps(data, default=str)),
    )


def _error(code: str, message: str, detail: dict[str, Any] | None = None) -> types.CallToolResult:
    payload = {"error": code, "message": message, **(detail or {})}
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, default=str))],
        is_error=True,
    )


@asynccontextmanager
async def build(settings: Settings) -> AsyncIterator[FinPilotMCP]:
    """Wire the same services the API uses for tools (Text-to-SQL, hybrid retrieval)."""
    from app.main import _text_to_sql
    from app.rag.rerank import build_reranker
    from app.rag.retrieval import HybridRetriever

    db = Database(settings)
    gateway = build_gateway(settings, db)
    try:
        services: dict[str, Any] = {
            "text_to_sql": await _text_to_sql(settings, db, gateway),
            "retriever": HybridRetriever(
                gateway,
                build_reranker(settings.rerank_provider, settings.rerank_model),
                rewrites=settings.rag_rewrites,
            ),
        }
        yield FinPilotMCP(
            settings, db, gateway, services=services, env_token=os.environ.get("FINPILOT_API_TOKEN")
        )
    finally:
        await db.dispose()


class RequireBearer:
    """Reject HTTP requests without a personal API token before they reach the MCP layer.

    Only the shape is checked here; ``FinPilotMCP.principal`` verifies the token on every call.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode("latin-1")
            if not auth.lower().startswith(f"bearer {API_TOKEN_PREFIX}"):
                from starlette.responses import JSONResponse

                body = {"error": "unauthorized", "message": "Bearer personal API token required"}
                response = JSONResponse(body, status_code=401,
                                        headers={"WWW-Authenticate": "Bearer"})  # fmt: skip
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


async def _serve_stdio(app: FinPilotMCP) -> None:
    from mcp.server.stdio import stdio_server

    server = app.server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{PRODUCT_NAME} MCP server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json, stream=sys.stderr)

    import anyio

    if args.transport == "stdio":

        async def run() -> None:
            async with build(settings) as app:
                await _serve_stdio(app)

        anyio.run(run)
        return

    import uvicorn
    from starlette.applications import Starlette
    from starlette.middleware import Middleware
    from starlette.routing import Mount

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with build(settings) as app:
            server = app.server()
            http = server.streamable_http_app(stateless_http=True, host=args.host)
            outer.router.routes.append(Mount("/", app=http))
            async with server.session_manager.run():
                yield

    outer = Starlette(lifespan=lifespan, middleware=[Middleware(RequireBearer)])
    uvicorn.run(outer, host=args.host, port=args.port, log_config=None)


if __name__ == "__main__":
    main()
