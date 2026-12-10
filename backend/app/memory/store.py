"""Per-user long-term memory in Postgres (pgvector), always under RLS.

* ``recall`` -- top-k by cosine similarity to the current question, above a relevance floor;
  falls back to the most recent memories when embeddings are unavailable.
* ``add`` -- dedups by embedding similarity (and exact text), masks sensitive identifiers.
* ``delete`` -- soft delete that wipes the content and vector immediately; the row itself is
  purged by a worker cron after ``retention_days`` (kept briefly only as an audit stub).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Memory
from app.db.session import Database
from app.guardrails.pii import PiiRedactor
from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.schemas.memory import MemoryCandidate

log = get_logger(__name__)

DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "
DUPLICATE_DISTANCE = 0.12  # cosine distance under which a candidate repeats a memory
RELEVANCE_DISTANCE = 0.6  # recall floor
WIPED = "[deleted]"


class PgMemoryStore:
    def __init__(
        self,
        db: Database,
        gateway: LLMGateway | None,
        redactor: PiiRedactor | None = None,
        *,
        max_per_user: int = 200,
    ) -> None:
        self.db = db
        self.gateway = gateway
        self.redactor = redactor
        self.max_per_user = max_per_user

    async def _embed(self, texts: Sequence[str]) -> list[list[float]] | None:
        if self.gateway is None or not texts:
            return None
        try:
            return await self.gateway.embed(list(texts))
        except LLMUnavailableError:
            log.warning("memory.embeddings_unavailable", n=len(texts))
            return None

    # ------------------------------------------------------------------ read

    async def recall(self, user_id: uuid.UUID, query: str, k: int = 5) -> list[str]:
        vectors = await self._embed([QUERY_PREFIX + query])
        async with self.db.session(user_id) as s:
            live = select(Memory).where(Memory.user_id == user_id, Memory.deleted_at.is_(None))
            if vectors is not None:
                distance = Memory.embedding.cosine_distance(vectors[0])
                rows = await s.scalars(
                    live.where(Memory.embedding.is_not(None), distance <= RELEVANCE_DISTANCE)
                    .order_by(distance)
                    .limit(k)
                )
            else:
                rows = await s.scalars(live.order_by(Memory.created_at.desc()).limit(k))
            return [m.content for m in rows]

    async def list_for_user(self, user_id: uuid.UUID) -> list[Memory]:
        async with self.db.session(user_id) as s:
            rows = await s.scalars(
                select(Memory)
                .where(Memory.user_id == user_id, Memory.deleted_at.is_(None))
                .order_by(Memory.created_at.desc())
            )
            return list(rows)

    async def contents(self, user_id: uuid.UUID) -> list[str]:
        return [m.content for m in await self.list_for_user(user_id)]

    # ------------------------------------------------------------------ write

    async def add(
        self,
        user_id: uuid.UUID,
        candidates: Sequence[MemoryCandidate],
        source_thread: str | None = None,
    ) -> list[Memory]:
        cleaned: list[MemoryCandidate] = []
        for c in candidates:
            content = " ".join(c.content.split())
            if self.redactor is not None:
                content, _ = self.redactor.mask_sensitive(content)
            if content:
                cleaned.append(MemoryCandidate(kind=c.kind, content=content))
        if not cleaned:
            return []
        vectors = await self._embed([DOC_PREFIX + c.content for c in cleaned])
        created: list[Memory] = []
        async with self.db.session(user_id) as s:
            count = await s.scalar(
                select(func.count())
                .select_from(Memory)
                .where(Memory.user_id == user_id, Memory.deleted_at.is_(None))
            )
            room = self.max_per_user - int(count or 0)
            for i, c in enumerate(cleaned):
                if room <= 0:
                    log.info("memory.full", user_id=str(user_id))
                    break
                vector = vectors[i] if vectors is not None else None
                if await self._is_duplicate(s, user_id, c.content, vector):
                    continue
                memory = Memory(
                    user_id=user_id,
                    kind=c.kind,
                    content=c.content,
                    source_thread=source_thread,
                    embedding=vector,
                )
                s.add(memory)
                created.append(memory)
                room -= 1
            await s.flush()
        log.info("memory.added", user_id=str(user_id), n=len(created))
        return created

    @staticmethod
    async def _is_duplicate(
        s: AsyncSession, user_id: uuid.UUID, content: str, vector: list[float] | None
    ) -> bool:
        live = select(Memory.id).where(Memory.user_id == user_id, Memory.deleted_at.is_(None))
        if await s.scalar(live.where(func.lower(Memory.content) == content.lower()).limit(1)):
            return True
        if vector is None:
            return False
        distance = Memory.embedding.cosine_distance(vector)
        near = await s.scalar(
            live.where(Memory.embedding.is_not(None), distance <= DUPLICATE_DISTANCE).limit(1)
        )
        return near is not None

    async def delete(self, user_id: uuid.UUID, memory_id: uuid.UUID | None = None) -> int:
        """Soft-delete one memory (or all of them): content and vector are wiped now."""
        async with self.db.session(user_id) as s:
            stmt = update(Memory).where(Memory.user_id == user_id, Memory.deleted_at.is_(None))
            if memory_id is not None:
                stmt = stmt.where(Memory.id == memory_id)
            result = await s.execute(
                stmt.values(deleted_at=datetime.now(UTC), content=WIPED, embedding=None)
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def purge(self, user_id: uuid.UUID, retention_days: int = 7) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        async with self.db.session(user_id) as s:
            result = await s.execute(
                delete(Memory).where(Memory.user_id == user_id, Memory.deleted_at < cutoff)
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]
