"""Hybrid retrieval (ADR-0006).

For each query (the original plus up to N LLM rewrites): a pgvector cosine search and a
Postgres full-text search (``websearch_to_tsquery`` + ``ts_rank_cd``, BM25-like), both with
metadata filters. The ranked lists are fused with Reciprocal Rank Fusion (k=60), and the top
candidates are reranked by a cross-encoder when one is configured.

Runs inside the caller's RLS session: a user sees their own documents plus the shared
knowledge base, never another user's documents.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway, LLMUnavailableError, StructuredOutputError
from app.prompts import render_prompt
from app.rag.rerank import NoReranker, Reranker

log = structlog.get_logger(__name__)
QUERY_PREFIX = "search_query: "
RRF_K = 60
Scope = Literal["kb", "mine", "all"]


@dataclass
class RetrievalFilter:
    scope: Scope = "all"
    doc_types: list[str] | None = None
    date_from: date | None = None
    date_to: date | None = None


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    doc_type: str
    content: str
    source_uri: str | None
    heading: str
    fused_score: float
    ranks: dict[str, int] = field(default_factory=dict)
    rerank_score: float | None = None
    is_kb: bool = True


@dataclass
class RetrievalTrace:
    queries: list[str]
    candidates: int
    reranker: str
    latency_ms: float


class QueryRewrites(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=5)


class HybridRetriever:
    def __init__(
        self,
        gateway: LLMGateway | None,
        reranker: Reranker | None = None,
        *,
        per_list: int = 20,
        candidates: int = 20,
        rewrites: int = 2,
        max_distance: float = 0.75,
    ) -> None:
        self.gateway = gateway
        self.reranker = reranker or NoReranker()
        self.per_list = per_list
        self.candidates = candidates
        self.rewrites = rewrites
        self.max_distance = max_distance  # cosine distance ceiling: drop unrelated neighbours

    async def rewrite(self, question: str, ctx: CallContext | None) -> list[str]:
        if self.gateway is None or self.rewrites <= 0:
            return []
        prompt = render_prompt("rag/rewrite", question=question, n=self.rewrites)
        try:
            out = await self.gateway.structured(
                "router", [{"role": "user", "content": prompt}], QueryRewrites, ctx=ctx
            )
        except (StructuredOutputError, LLMUnavailableError):
            return []
        seen = {question.strip().lower()}
        queries = []
        for q in out.queries:
            if q.strip() and q.strip().lower() not in seen:
                seen.add(q.strip().lower())
                queries.append(q.strip())
        return queries[: self.rewrites]

    def _filtered(self, stmt: Select[Any], user_id: uuid.UUID, f: RetrievalFilter) -> Select[Any]:
        conds: list[ColumnElement[bool]] = []
        if f.scope == "kb":
            conds.append(Chunk.user_id.is_(None))
        elif f.scope == "mine":
            conds.append(Chunk.user_id == user_id)
        else:
            conds.append(or_(Chunk.user_id.is_(None), Chunk.user_id == user_id))
        if f.doc_types:
            conds.append(Chunk.doc_type.in_(f.doc_types))
        if f.date_from:
            conds.append(or_(Chunk.date_to.is_(None), Chunk.date_to >= f.date_from))
        if f.date_to:
            conds.append(or_(Chunk.date_from.is_(None), Chunk.date_from <= f.date_to))
        conds.append(Document.flagged_injection.is_(False))
        return stmt.join(Document, Document.id == Chunk.document_id).where(and_(*conds))

    async def _vector_ids(
        self, s: AsyncSession, user_id: uuid.UUID, vector: list[float], f: RetrievalFilter
    ) -> list[uuid.UUID]:
        distance = Chunk.embedding.cosine_distance(vector)
        stmt = (
            self._filtered(select(Chunk.id), user_id, f)
            .where(Chunk.embedding.is_not(None), distance <= self.max_distance)
            .order_by(distance)
            .limit(self.per_list)
        )
        return list(await s.scalars(stmt))

    async def _text_ids(
        self, s: AsyncSession, user_id: uuid.UUID, query: str, f: RetrievalFilter
    ) -> list[uuid.UUID]:
        # OR the terms (websearch syntax ANDs them, which is too strict for questions)
        terms = [t for t in "".join(c if c.isalnum() else " " for c in query).split() if len(t) > 1]
        if not terms:
            return []
        tsq = func.to_tsquery("english", " | ".join(terms))
        rank = func.ts_rank_cd(Chunk.tsv, tsq, 32)
        stmt = (
            self._filtered(select(Chunk.id), user_id, f)
            .where(Chunk.tsv.op("@@")(tsq))
            .order_by(rank.desc())
            .limit(self.per_list)
        )
        return list(await s.scalars(stmt))

    async def search(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        question: str,
        filters: RetrievalFilter | None = None,
        *,
        top_k: int = 5,
        multi_query: bool = True,
        ctx: CallContext | None = None,
    ) -> tuple[list[RetrievedChunk], RetrievalTrace]:
        start = time.perf_counter()
        f = filters or RetrievalFilter()
        queries = [question, *(await self.rewrite(question, ctx) if multi_query else [])]
        vectors: list[list[float]] | None = None
        if self.gateway is not None:
            try:
                vectors = await self.gateway.embed([QUERY_PREFIX + q for q in queries], ctx=ctx)
            except LLMUnavailableError:
                log.warning("retrieval.embeddings_unavailable")
        lists: dict[str, list[uuid.UUID]] = {}
        for i, q in enumerate(queries):
            if vectors is not None:
                lists[f"vec:{i}"] = await self._vector_ids(session, user_id, vectors[i], f)
            lists[f"fts:{i}"] = await self._text_ids(session, user_id, q, f)

        fused: dict[uuid.UUID, float] = {}
        ranks: dict[uuid.UUID, dict[str, int]] = {}
        for name, ids in lists.items():
            for rank, cid in enumerate(ids, start=1):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)
                ranks.setdefault(cid, {})[name] = rank
        top = sorted(fused, key=lambda c: -fused[c])[: self.candidates]
        rows = (
            {
                r.Chunk.id: r
                for r in (
                    await session.execute(
                        select(Chunk, Document.title, Document.source_uri)
                        .join(Document, Document.id == Chunk.document_id)
                        .where(Chunk.id.in_(top))
                    )
                ).all()
            }
            if top
            else {}
        )
        results = [
            RetrievedChunk(
                chunk_id=cid,
                document_id=rows[cid].Chunk.document_id,
                title=rows[cid].title,
                doc_type=rows[cid].Chunk.doc_type,
                content=rows[cid].Chunk.content,
                source_uri=rows[cid].source_uri,
                heading=str((rows[cid].Chunk.meta or {}).get("heading", "")),
                fused_score=round(fused[cid], 5),
                ranks=ranks[cid],
                is_kb=rows[cid].Chunk.user_id is None,
            )
            for cid in top
            if cid in rows
        ]
        scores = await self.reranker.scores(question, [r.content for r in results])
        if scores is not None:
            for r, sc in zip(results, scores, strict=True):
                r.rerank_score = round(sc, 4)
            results.sort(key=lambda r: -(r.rerank_score or 0.0))
        trace = RetrievalTrace(
            queries,
            len(results),
            self.reranker.name if scores is not None else "none",
            round((time.perf_counter() - start) * 1000, 1),
        )
        return results[:top_k], trace
