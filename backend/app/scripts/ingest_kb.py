"""Ingest the curated knowledge base (app/rag/kb/*.md) as shared documents (user_id NULL).

    python -m app.scripts.ingest_kb [--embed-missing]

Runs as the admin role (KB rows are writable only by it, migration 0005). Idempotent: an
unchanged article is skipped by content hash, and an edited article replaces the old version.
If the embedding model is down, chunks are stored for full-text search and ``--embed-missing``
fills in vectors later.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import yaml
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.logging import configure_logging, get_logger
from app.core.settings import Settings, get_settings
from app.db.models import Chunk, Document
from app.llm.factory import build_gateway
from app.rag.chunking import SemanticChunker
from app.rag.ingest import IngestService, content_hash

log = get_logger(__name__)
KB_DIR = Path(__file__).resolve().parents[1] / "rag" / "kb"


def load_articles(directory: Path = KB_DIR) -> list[tuple[str, dict[str, object], str]]:
    out = []
    for path in sorted(directory.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        meta: dict[str, object] = {}
        if raw.startswith("---\n"):
            end = raw.index("\n---\n", 4)
            meta = yaml.safe_load(raw[4:end]) or {}
        out.append((path.stem, meta, raw))
    return out


async def ingest_kb(
    settings: Settings, embed_missing: bool = False, reembed: bool = False
) -> dict[str, int]:
    """Ingest the curated KB idempotently.

    ``reembed`` re-embeds every KB chunk in a fixed order (article slug, chunk ordinal), so the
    embedding requests are byte-identical on any database: the eval cassettes depend on it.
    """
    engine = create_async_engine(str(settings.database_admin_url))
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    gateway = build_gateway(settings, None)
    service = IngestService(gateway, SemanticChunker(None))  # structural chunks: KB is curated
    stats = {"created": 0, "unchanged": 0, "replaced": 0, "embedded": 0}
    try:
        for slug, meta, raw in load_articles():
            async with sessions() as s, s.begin():
                previous = list(
                    await s.scalars(
                        select(Document).where(
                            Document.user_id.is_(None),
                            Document.doc_type == "kb",
                            Document.meta["slug"].astext == slug,
                        )
                    )
                )
                if any(d.content_hash == content_hash(raw) for d in previous):
                    stats["unchanged"] += 1
                    continue
                if previous:
                    await s.execute(
                        delete(Document).where(Document.id.in_([d.id for d in previous]))
                    )
                    stats["replaced"] += 1
                sources = meta.get("sources") or []
                result = await service.ingest(
                    s,
                    user_id=None,
                    title=str(meta.get("title", slug)),
                    doc_type="kb",
                    text=raw,
                    source_uri=str(sources[0]) if isinstance(sources, list) and sources else None,
                    mime_type="text/markdown",
                    embed=not reembed,  # reembed: one fixed-order batch below, on any database
                    meta={
                        "slug": slug,
                        "topic": meta.get("topic"),
                        "as_of": str(meta.get("as_of")),
                        "sources": sources,
                    },
                )
                stats["created"] += int(result.created)
        if reembed:
            async with sessions() as s, s.begin():
                chunks = list(
                    await s.scalars(
                        select(Chunk)
                        .join(Document, Document.id == Chunk.document_id)
                        .where(Chunk.user_id.is_(None), Document.doc_type == "kb")
                        .order_by(Document.meta["slug"].astext, Chunk.ordinal)
                    )
                )
                vectors = await service.embed([c.content for c in chunks])
                if vectors is not None:
                    for chunk, vec in zip(chunks, vectors, strict=True):
                        chunk.embedding = vec
                    stats["embedded"] = len(chunks)
        elif embed_missing:
            async with sessions() as s, s.begin():
                stats["embedded"] = await service.backfill(s)
    finally:
        await engine.dispose()
    log.info("kb.ingested", **stats)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embed-missing", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    asyncio.run(ingest_kb(settings, args.embed_missing))


if __name__ == "__main__":
    main()
