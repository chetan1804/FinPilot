"""Ingestion: text -> chunks -> embeddings -> documents/chunks rows (idempotent by content hash).

The caller passes the session, so the RLS identity is explicit: a user session for personal
documents, and the admin session for the shared knowledge base (user_id NULL, migration 0005).
If embeddings are unavailable, chunks are stored without vectors (full-text search still
works) and the document is marked ``partial`` so a backfill can complete it.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document
from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.rag.chunking import SemanticChunker, TextChunk

log = structlog.get_logger(__name__)
DOC_PREFIX = "search_document: "  # nomic-embed-text task prefix; harmless for other models

InjectionCheck = Callable[[str], Awaitable[bool]]


@dataclass
class IngestResult:
    document_id: uuid.UUID
    created: bool
    chunks: int
    embedded: bool
    flagged_injection: bool = False


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class IngestService:
    def __init__(
        self,
        gateway: LLMGateway | None,
        chunker: SemanticChunker | None = None,
        injection_check: InjectionCheck | None = None,
    ) -> None:
        self.gateway = gateway
        self.chunker = chunker or SemanticChunker(None)
        self.injection_check = injection_check

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        if self.gateway is None or not texts:
            return None
        try:
            return await self.gateway.embed([DOC_PREFIX + t for t in texts])
        except LLMUnavailableError:
            log.warning("ingest.embeddings_unavailable", n=len(texts))
            return None

    async def ingest(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID | None,
        title: str,
        doc_type: str,
        text: str,
        source_uri: str | None = None,
        mime_type: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        meta: dict[str, Any] | None = None,
        embed: bool = True,
    ) -> IngestResult:
        """Store a document and its chunks. ``embed=False`` defers vectors to a later backfill."""
        digest = content_hash(text)
        existing = await session.scalar(
            select(Document).where(
                Document.content_hash == digest,
                Document.user_id.is_(None) if user_id is None else Document.user_id == user_id,
            )
        )
        if existing is not None:
            n = len(
                list(
                    await session.scalars(select(Chunk.id).where(Chunk.document_id == existing.id))
                )
            )
            return IngestResult(
                existing.id, False, n, existing.status == "ready", existing.flagged_injection
            )

        flagged = bool(self.injection_check and await self.injection_check(text))
        chunks: list[TextChunk] = await self.chunker.chunk(text)
        vectors = await self.embed([c.content for c in chunks]) if embed else None
        document = Document(
            user_id=user_id,
            doc_type=doc_type,
            title=title[:255],
            source_uri=source_uri,
            content_hash=digest,
            mime_type=mime_type,
            status="ready" if vectors is not None else "partial",
            date_from=date_from,
            date_to=date_to,
            meta=meta or {},
            flagged_injection=flagged,
        )
        session.add(document)
        await session.flush()
        for i, chunk in enumerate(chunks):
            session.add(
                Chunk(
                    user_id=user_id,
                    document_id=document.id,
                    ordinal=chunk.ordinal,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    doc_type=doc_type,
                    date_from=date_from,
                    date_to=date_to,
                    meta={
                        "heading": chunk.heading,
                        "title": title,
                        **({"source": source_uri} if source_uri else {}),
                    },
                    embedding=vectors[i] if vectors is not None else None,
                )
            )
        await session.flush()
        log.info(
            "ingest.document",
            doc_type=doc_type,
            chunks=len(chunks),
            embedded=vectors is not None,
            flagged=flagged,
        )
        return IngestResult(document.id, True, len(chunks), vectors is not None, flagged)

    async def backfill(self, session: AsyncSession, limit: int = 500) -> int:
        """Embed chunks stored without vectors (visible ones, under the session's RLS)."""
        rows = list(
            await session.scalars(
                select(Chunk)
                .where(Chunk.embedding.is_(None))
                .order_by(Chunk.created_at)
                .limit(limit)
            )
        )
        vectors = await self.embed([r.content for r in rows])
        if vectors is None:
            return 0
        for row, vec in zip(rows, vectors, strict=True):
            row.embedding = vec
        doc_ids = {r.document_id for r in rows}
        await session.flush()
        for doc_id in doc_ids:
            missing = await session.scalar(
                select(Chunk.id)
                .where(Chunk.document_id == doc_id, Chunk.embedding.is_(None))
                .limit(1)
            )
            if missing is None:
                await session.execute(
                    update(Document).where(Document.id == doc_id).values(status="ready")
                )
        return len(rows)
