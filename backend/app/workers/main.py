"""ARQ worker: background jobs (ingestion, categorisation, memory extraction, scans)."""

from __future__ import annotations

import uuid
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

from arq import cron, func
from arq.connections import RedisSettings
from sqlalchemy import delete, or_, select

from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.db.models import RefreshToken, User
from app.db.session import Database
from app.guardrails.pii import PiiRedactor
from app.llm.budget import CallContext
from app.llm.factory import build_gateway
from app.memory.extract import MemoryExtractor
from app.memory.store import PgMemoryStore
from app.observability.tracing import setup_tracing
from app.rag.ingest import IngestService
from app.services.categorization import CategorizationService
from app.services.portfolio import NavRefreshService

log = get_logger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    setup_tracing(settings, service="finpilot-worker")
    ctx["settings"] = settings
    ctx["db"] = Database(settings)
    redactor = PiiRedactor(settings.pii_spacy_model) if settings.pii_redaction else None
    ctx["gateway"] = build_gateway(settings, ctx["db"], redactor)
    ctx["memory"] = PgMemoryStore(ctx["db"], ctx["gateway"], redactor)
    ctx["stack"] = AsyncExitStack()
    log.info("worker.startup")


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["stack"].aclose()
    await ctx["db"].dispose()
    log.info("worker.shutdown")


async def _graph(ctx: dict[str, Any]) -> Any:
    """The agent graph over the Postgres checkpointer, opened on first use (read-only here)."""
    if "graph" not in ctx:
        from app.agents.checkpointer import open_checkpointer
        from app.agents.graph import build_graph

        saver = await ctx["stack"].enter_async_context(
            open_checkpointer(str(ctx["settings"].database_url))
        )
        ctx["graph"] = build_graph(saver)
    return ctx["graph"]


async def purge_refresh_tokens(ctx: dict[str, Any]) -> int:
    """Delete refresh tokens that expired or were revoked more than a day ago."""
    db: Database = ctx["db"]
    cutoff = datetime.now(UTC) - timedelta(days=1)
    async with db.session() as s:
        result = await s.execute(
            delete(RefreshToken).where(
                or_(RefreshToken.expires_at < cutoff, RefreshToken.revoked_at < cutoff)
            )
        )
    removed = int(result.rowcount or 0)  # type: ignore[attr-defined]
    log.info("worker.purge_refresh_tokens", removed=removed)
    return removed


async def categorize_transactions(ctx: dict[str, Any], user_id: str, txn_ids: list[str]) -> int:
    """Categorise a (large) imported batch in the background, in chunks."""
    db: Database = ctx["db"]
    uid = uuid.UUID(user_id)
    done = 0
    for i in range(0, len(txn_ids), 200):
        chunk = [uuid.UUID(t) for t in txn_ids[i : i + 200]]
        async with db.session(uid) as s:
            svc = CategorizationService(s, uid, ctx["gateway"], CallContext(user_id=uid))
            done += len(await svc.categorize_transactions(chunk))
    log.info("worker.categorize_transactions", user_id=user_id, n=done)
    return done


async def embed_history(ctx: dict[str, Any], user_id: str) -> int:
    """Embed a user's transactions that have no vector yet (enables kNN categorisation)."""
    db: Database = ctx["db"]
    uid = uuid.UUID(user_id)
    async with db.session(uid) as s:
        n = await CategorizationService(s, uid, ctx["gateway"]).backfill_embeddings()
    log.info("worker.embed_history", user_id=user_id, n=n)
    return n


async def embed_documents(ctx: dict[str, Any], user_id: str) -> int:
    """Embed a user's document chunks stored while the embedding model was unavailable."""
    db: Database = ctx["db"]
    uid = uuid.UUID(user_id)
    async with db.session(uid) as s:
        n = await IngestService(ctx["gateway"]).backfill(s)
    log.info("worker.embed_documents", user_id=user_id, n=n)
    return n


async def refresh_navs(ctx: dict[str, Any]) -> dict[str, int]:
    """Download AMFI's daily NAV file and store today's NAV for every scheme a user holds."""
    import httpx

    from app.ingest.mf import parse_amfi_navs

    settings = ctx["settings"]
    if not settings.nav_refresh_enabled:
        return {"schemes": 0, "navs": 0}
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            response = await client.get(settings.amfi_nav_url)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("worker.refresh_navs.failed", error=str(exc))
        return {"schemes": 0, "navs": 0}
    navs = parse_amfi_navs(response.text)
    async with ctx["db"].session() as s:
        result = await NavRefreshService(s).apply(navs)
    log.info("worker.refresh_navs", parsed=len(navs), **result)
    return result


MEMORY_PROGRESS_TTL_S = 30 * 24 * 3600


async def extract_memories(ctx: dict[str, Any], user_id: str, thread_id: str) -> int:
    """Runs after a thread goes idle (deferred, one job per thread): extract durable memories
    from the messages added since the last run."""
    graph = await _graph(ctx)
    snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    messages = list((snapshot.values or {}).get("messages", []))
    key = f"fp:mem:done:{thread_id}"
    done = int(await ctx["redis"].get(key) or 0)
    if len(messages) <= done:
        return 0
    new = messages[max(0, done - 2) :]  # one previous exchange for context
    extractor = MemoryExtractor(ctx["gateway"], ctx["memory"])
    created = await extractor.run(uuid.UUID(user_id), new, thread_id)
    await ctx["redis"].set(key, len(messages), ex=MEMORY_PROGRESS_TTL_S)
    log.info("worker.extract_memories", thread_id=thread_id, created=created)
    return created


async def purge_memories(ctx: dict[str, Any]) -> int:
    """Hard-delete memories soft-deleted more than `memory_retention_days` ago."""
    db: Database = ctx["db"]
    async with db.session() as s:
        users = list(await s.scalars(select(User.id)))
    removed = 0
    for uid in users:
        removed += await ctx["memory"].purge(uid, ctx["settings"].memory_retention_days)
    log.info("worker.purge_memories", removed=removed)
    return removed


FUNCTIONS: list[Any] = [
    purge_refresh_tokens,
    categorize_transactions,
    embed_history,
    embed_documents,
    # keep_result=0 so the per-thread job id can be reused as soon as the job has run
    func(extract_memories, keep_result=0, max_tries=2),
    purge_memories,
    func(refresh_navs, keep_result=0, max_tries=2),
]
CRON_JOBS: list[Any] = [
    cron(purge_refresh_tokens, hour={3}, minute={15}),
    cron(purge_memories, hour={3}, minute={30}),
    # AMFI publishes by ~23:00 IST; 18:30 and 02:30 UTC catch the evening and a late file
    cron(refresh_navs, hour={2, 18}, minute={30}),
]


class WorkerSettings:
    functions = FUNCTIONS
    cron_jobs = CRON_JOBS
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(str(get_settings().redis_url))
    max_jobs = 10
    job_timeout = 600
