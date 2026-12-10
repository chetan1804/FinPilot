"""RAG tools for the knowledge and document specialists."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Document
from app.rag.retrieval import HybridRetriever, RetrievalFilter
from app.schemas.documents import ReceiptDraft
from app.services.receipts import ReceiptService
from app.tools.base import Tool, ToolContext, ToolError

EXCERPT_CHARS = 900


class SearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300, description="What to look up.")
    scope: Literal["all", "kb", "mine"] = Field(
        default="all",
        description="'kb' = finance knowledge base, 'mine' = the user's uploaded documents.",
    )
    doc_type: Literal["kb", "statement", "receipt", "note", "pdf"] | None = None
    top_k: int = Field(default=4, ge=1, le=8)


class Passage(BaseModel):
    chunk_id: uuid.UUID
    title: str
    section: str
    doc_type: str
    source: str | None
    excerpt: str
    score: float


class SearchOut(BaseModel):
    query: str
    queries_used: list[str]
    reranker: str
    results: list[Passage]


async def search_knowledge(ctx: ToolContext, args: SearchArgs) -> SearchOut:
    retriever = ctx.services.get("retriever")
    if not isinstance(retriever, HybridRetriever):
        raise ToolError("unavailable", "knowledge search is not configured")
    filters = RetrievalFilter(
        scope=args.scope, doc_types=[args.doc_type] if args.doc_type else None
    )
    async with ctx.db.session(ctx.user_id) as s:
        results, trace = await retriever.search(
            s, ctx.user_id, args.query, filters, top_k=args.top_k, ctx=ctx.call
        )
    if not results:
        raise ToolError(
            "no_results",
            "nothing relevant found",
            hint="say the knowledge base does not cover this; do not guess",
        )
    return SearchOut(
        query=args.query,
        queries_used=trace.queries,
        reranker=trace.reranker,
        results=[
            Passage(
                chunk_id=r.chunk_id,
                title=r.title,
                section=r.heading,
                doc_type=r.doc_type,
                source=r.source_uri,
                excerpt=r.content[:EXCERPT_CHARS],
                score=r.rerank_score if r.rerank_score is not None else r.fused_score,
            )
            for r in results
        ],
    )


class ListDocumentsArgs(BaseModel):
    doc_type: Literal["statement", "receipt", "note", "pdf"] | None = None


class DocumentBrief(BaseModel):
    id: uuid.UUID
    title: str
    doc_type: str
    date_from: date | None
    date_to: date | None


class DocumentList(BaseModel):
    documents: list[DocumentBrief]


async def list_documents(ctx: ToolContext, args: ListDocumentsArgs) -> DocumentList:
    async with ctx.db.session(ctx.user_id) as s:
        stmt = (
            select(Document)
            .where(Document.user_id == ctx.user_id)
            .order_by(Document.created_at.desc())
            .limit(30)
        )
        if args.doc_type:
            stmt = stmt.where(Document.doc_type == args.doc_type)
        docs = list(await s.scalars(stmt))
    return DocumentList(
        documents=[
            DocumentBrief(
                id=d.id,
                title=d.title,
                doc_type=d.doc_type,
                date_from=d.date_from,
                date_to=d.date_to,
            )
            for d in docs
        ]
    )


class ReadReceiptArgs(BaseModel):
    document_id: uuid.UUID | None = Field(
        default=None, description="Receipt document id; default the latest."
    )


async def read_receipt(ctx: ToolContext, args: ReadReceiptArgs) -> ReceiptDraft:
    async with ctx.db.session(ctx.user_id) as s:
        doc_id = args.document_id
        if doc_id is None:
            doc_id = await s.scalar(
                select(Document.id)
                .where(Document.user_id == ctx.user_id, Document.doc_type == "receipt")
                .order_by(Document.created_at.desc())
                .limit(1)
            )
            if doc_id is None:
                raise ToolError(
                    "not_found",
                    "no receipts uploaded yet",
                    hint="ask the user to upload a receipt image",
                )
        return await ReceiptService.get_draft(s, ctx.user_id, doc_id)


KNOWLEDGE_TOOLS: list[Tool] = [
    Tool(
        "search_knowledge",
        "Search the finance knowledge base (budgeting, Indian tax sections like 80C/80D, HRA, "
        "credit, UPI safety, glossary) and the user's uploaded documents. Returns passages "
        "with ids to cite.",
        SearchArgs,
        search_knowledge,
        tags=frozenset({"knowledge", "document"}),
    ),
    Tool(
        "list_documents",
        "List the user's uploaded documents (statements, receipts, notes).",
        ListDocumentsArgs,
        list_documents,
        tags=frozenset({"document"}),
    ),
    Tool(
        "read_receipt",
        "Read the transaction draft extracted from an uploaded receipt, with "
        "field-level confidence and fields needing review.",
        ReadReceiptArgs,
        read_receipt,
        tags=frozenset({"document"}),
    ),
]
