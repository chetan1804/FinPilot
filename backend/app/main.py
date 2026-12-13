"""FastAPI application factory."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.agents.checkpointer import open_checkpointer
from app.agents.graph import build_graph
from app.agents.guard import PipelineGuard
from app.agents.runner import ChatRunner
from app.api.errors import install_error_handlers
from app.api.routes import (
    admin,
    auth,
    chat,
    documents,
    emergency,
    family,
    finance,
    goal_planner,
    health,
    insights,
    insurance,
    memories,
    networth,
    portfolio,
    retirement,
    simulate,
    sql,
    tax_saver,
    upcoming,
)
from app.core.brand import PRODUCT_NAME
from app.core.logging import configure_logging, get_logger
from app.core.ratelimit import RateLimiter
from app.core.settings import Settings, get_settings
from app.db.session import Database
from app.guardrails.pii import PiiRedactor
from app.guardrails.pipeline import build_guardrails
from app.llm.factory import build_gateway
from app.llm.gateway import LLMGateway
from app.llm.semantic_cache import SemanticCache
from app.memory.store import PgMemoryStore
from app.observability.metrics import HTTP_LATENCY, HTTP_REQUESTS
from app.observability.tracing import setup_tracing
from app.rag.chunking import SemanticChunker
from app.rag.ingest import IngestService
from app.rag.rerank import build_reranker
from app.rag.retrieval import HybridRetriever
from app.services.receipts import ReceiptService
from app.services.text_to_sql import TextToSqlService
from app.sql.catalog import SchemaCatalog
from app.tools import default_registry

log = get_logger(__name__)


async def _text_to_sql(
    settings: Settings, db: Database, gateway: LLMGateway
) -> TextToSqlService | None:
    try:
        catalog = await SchemaCatalog.load(db.readonly_engine)
    except Exception as exc:  # e.g. migrations not applied yet: the rest of the API still works
        log.warning("text_to_sql.disabled", error=f"{type(exc).__name__}: {exc}"[:300])
        return None
    return TextToSqlService(
        gateway,
        db.readonly_engine,
        catalog,
        max_retries=settings.sql_max_retries,
        max_rows=settings.sql_max_rows,
        currency=settings.base_currency,
    )


class UnsafeProductionSettingsError(RuntimeError):
    """Raised at startup when ENV=prod with settings only fit for local use."""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if settings.is_production and (problems := settings.production_problems()):
        raise UnsafeProductionSettingsError("refusing to start: " + "; ".join(problems))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.db = Database(settings)
        app.state.redis = Redis.from_url(str(settings.redis_url), decode_responses=False)
        app.state.rate_limiter = RateLimiter(app.state.redis, settings.rate_limit_window_seconds)
        redactor = PiiRedactor(settings.pii_spacy_model) if settings.pii_redaction else None
        app.state.gateway = build_gateway(settings, app.state.db, redactor)
        app.state.guardrails = build_guardrails(settings, app.state.gateway, redactor)
        app.state.arq = await create_pool(RedisSettings.from_dsn(str(settings.redis_url)))
        app.state.semantic_cache = SemanticCache(
            app.state.redis,
            app.state.gateway,
            threshold=settings.semantic_cache_threshold,
            enabled=settings.semantic_cache_enabled,
        )
        app.state.text_to_sql = await _text_to_sql(settings, app.state.db, app.state.gateway)
        app.state.tool_registry = default_registry()
        app.state.ingest = IngestService(
            app.state.gateway,
            SemanticChunker(app.state.gateway),
            injection_check=app.state.guardrails.flag_document,
        )
        app.state.retriever = HybridRetriever(
            app.state.gateway,
            build_reranker(settings.rerank_provider, settings.rerank_model),
            rewrites=settings.rag_rewrites,
        )
        app.state.receipts = ReceiptService(app.state.gateway, app.state.ingest)
        app.state.guard = PipelineGuard(app.state.guardrails)
        app.state.memory = (
            PgMemoryStore(app.state.db, app.state.gateway, redactor)
            if settings.memory_enabled
            else None
        )
        stack = AsyncExitStack()
        app.state.checkpointer = await stack.enter_async_context(
            open_checkpointer(str(settings.database_url))
        )
        app.state.chat_runner = ChatRunner(
            build_graph(app.state.checkpointer), app.state.semantic_cache
        )
        app.state.shutting_down = False
        log.info("app.startup", env=settings.env)
        try:
            yield
        finally:
            # Graceful shutdown: fail readiness first, then release pools.
            app.state.shutting_down = True
            await stack.aclose()
            await app.state.arq.aclose()
            await app.state.redis.aclose()
            await app.state.db.dispose()
            log.info("app.shutdown")

    app = FastAPI(
        title=f"{PRODUCT_NAME} API",
        version="0.1.0",
        description=(
            "Agentic personal finance assistant. All numbers in assistant answers are computed "
            "by deterministic tools and cite their sources. Write actions require confirmation."
        ),
        lifespan=lifespan,
        # No public schema or docs UI in production: the API is reachable from the internet.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    setup_tracing(settings, app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    security_headers = {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "no-referrer",
        "cross-origin-resource-policy": "same-site",
    }
    if settings.is_production:
        security_headers["strict-transport-security"] = "max-age=31536000; includeSubDomains"

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        elapsed = time.perf_counter() - start
        HTTP_REQUESTS.labels(request.method, path, str(response.status_code)).inc()
        HTTP_LATENCY.labels(request.method, path).observe(elapsed)
        response.headers["x-request-id"] = request_id
        response.headers.update(security_headers)
        if path not in ("/healthz", "/metrics"):
            log.info(
                "http.request",
                method=request.method,
                path=path,
                status=response.status_code,
                ms=round(elapsed * 1000, 1),
            )
        return response

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(finance.router)
    app.include_router(insights.router)
    app.include_router(simulate.router)
    app.include_router(portfolio.router)
    app.include_router(tax_saver.router)
    app.include_router(networth.router)
    app.include_router(goal_planner.router)
    app.include_router(retirement.router)
    app.include_router(upcoming.router)
    app.include_router(insurance.router)
    app.include_router(emergency.router)
    app.include_router(family.router)
    app.include_router(sql.router)
    app.include_router(chat.router)
    app.include_router(documents.router)
    app.include_router(memories.router)
    app.include_router(admin.router)
    return app
