"""Categorise transactions with the hybrid pipeline, against the user's own history."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence

from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Category, CategoryCorrection, CategorySource, Transaction
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway
from app.ml.categorizer import (
    CategorizeInput,
    CategoryDecision,
    FewShot,
    HybridCategorizer,
    KnnStage,
    LlmStage,
    Neighbor,
    RuleStage,
    compile_rules,
)
from app.observability.metrics import CATEGORIZATION
from app.prompts import render_prompt
from app.repositories.finance import CategoryRepository

log = get_logger(__name__)
TRUSTED_SOURCES = (CategorySource.USER, CategorySource.RULE)


_DIGITS = re.compile(r"\b\d{3,}\b|\S+@\S+")


def embedding_text(merchant: str | None, description: str) -> str:
    """Text embedded for kNN: merchant + narration without reference numbers and VPAs.
    The `classification:` prefix is nomic-embed's task instruction (ignored by other models)."""
    narration = _DIGITS.sub(" ", description.replace("/", " "))
    return "classification: " + " ".join(f"{merchant or ''} {narration}".split())


class LlmCategory(BaseModel):
    category: str = Field(description="Exactly one of the allowed category names, or 'Unknown'")
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=300)


class CategorizationService:
    def __init__(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        gateway: LLMGateway | None,
        ctx: CallContext | None = None,
    ) -> None:
        self.s = session
        self.user_id = user_id
        self.gateway = gateway
        self.ctx = (ctx or CallContext(user_id=user_id)).child("categorizer")
        self.categories = CategoryRepository(session)
        self._vectors: dict[str, list[float]] = {}

    async def build(self, use_llm: bool = True, use_knn: bool = True) -> HybridCategorizer:
        rules = await self.categories.rules(self.user_id)
        cats = {c.id: c.name for c in await self.categories.list_for_user(self.user_id)}
        rule_stage = RuleStage(
            compile_rules(
                [
                    (r.pattern, cats[r.category_id], r.priority, r.origin)
                    for r in rules
                    if r.category_id in cats
                ]
            )
        )
        knn = KnnStage(self._neighbors) if use_knn and self.gateway else None
        llm = None
        if use_llm and self.gateway:
            names = sorted(set(cats.values()))
            llm = LlmStage(self._llm_classify, names, self._few_shots)
        return HybridCategorizer(rule_stage, knn, llm)

    async def ensure_vectors(self, items: Sequence[CategorizeInput]) -> None:
        missing = [i for i in items if i.key not in self._vectors]
        if missing and self.gateway:
            vectors = await self.gateway.embed(
                [embedding_text(i.merchant, i.description) for i in missing], ctx=self.ctx
            )
            self._vectors.update({i.key: v for i, v in zip(missing, vectors, strict=True)})

    async def _neighbors(self, items: Sequence[CategorizeInput], k: int) -> list[list[Neighbor]]:
        await self.ensure_vectors(items)
        corrected = (
            select(CategoryCorrection.transaction_id)
            .where(CategoryCorrection.user_id == self.user_id)
            .scalar_subquery()
        )
        out: list[list[Neighbor]] = []
        for item in items:
            vec = self._vectors[item.key]
            distance = Transaction.embedding.cosine_distance(vec).label("d")
            stmt = (
                select(Category.name, distance, Transaction.id.in_(corrected))
                .join(Category, Category.id == Transaction.category_id)
                .where(
                    and_(
                        Transaction.user_id == self.user_id,
                        Transaction.embedding.is_not(None),
                        Transaction.category_source.in_(TRUSTED_SOURCES),
                        Transaction.id != _maybe_uuid(item.key),
                    )
                )
                .order_by(distance)
                .limit(k)
            )
            rows = (await self.s.execute(stmt)).all()
            out.append([Neighbor(name, float(d), bool(corr)) for name, d, corr in rows])
        return out

    async def _few_shots(self, item: CategorizeInput) -> list[FewShot]:
        """The user's corrections most similar to this item (by embedding), up to 6."""
        await self.ensure_vectors([item])
        vec = self._vectors[item.key]
        distance = Transaction.embedding.cosine_distance(vec)
        stmt = (
            select(CategoryCorrection.description_raw, Category.name)
            .join(Transaction, Transaction.id == CategoryCorrection.transaction_id)
            .join(Category, Category.id == CategoryCorrection.to_category_id)
            .where(CategoryCorrection.user_id == self.user_id, Transaction.embedding.is_not(None))
            .order_by(distance)
            .limit(6)
        )
        return [FewShot(d, c) for d, c in (await self.s.execute(stmt)).all()]

    async def _llm_classify(
        self, item: CategorizeInput, categories: Sequence[str], examples: Sequence[FewShot]
    ) -> tuple[str | None, float, str]:
        assert self.gateway is not None
        prompt = render_prompt(
            "categorizer/classify",
            categories=list(categories),
            examples=list(examples),
            description=item.description,
            merchant=item.merchant,
            amount=item.amount,
        )
        result = await self.gateway.structured(
            "analysis", [{"role": "user", "content": prompt}], LlmCategory, ctx=self.ctx
        )
        category = result.category if result.category in categories else None
        return category, result.confidence, result.reason

    # ------------------------------------------------------------------ apply to transactions

    async def categorize_transactions(
        self, txn_ids: Sequence[uuid.UUID], use_llm: bool = True
    ) -> list[CategoryDecision]:
        if not txn_ids:
            return []
        stmt = select(Transaction).where(
            Transaction.user_id == self.user_id, Transaction.id.in_(txn_ids)
        )
        txns = list((await self.s.execute(stmt)).unique().scalars())
        items = [
            CategorizeInput(str(t.id), t.description_raw, t.merchant_norm or "", float(t.amount))
            for t in txns
        ]
        if self.gateway:
            await self.ensure_vectors(items)
            for t in txns:
                t.embedding = self._vectors[str(t.id)]
            await self.s.flush()
        pipeline = await self.build(use_llm=use_llm)
        decisions = await pipeline.categorize(items)
        names = {c.name: c.id for c in await self.categories.list_for_user(self.user_id)}
        by_id = {str(t.id): t for t in txns}
        for d in decisions:
            t = by_id[d.key]
            if t.category_source == CategorySource.USER:
                continue  # never override the user's own choice
            CATEGORIZATION.labels(d.source.value).inc()
            if d.category is not None:
                t.category_id = names[d.category]
                t.category_source = d.source
                t.category_confidence = d.confidence
            else:
                t.category_source = CategorySource.NONE
                t.category_confidence = d.confidence or None
        log.info(
            "categorize.batch",
            n=len(decisions),
            rule=pipeline.stats.rule,
            knn=pipeline.stats.knn,
            llm=pipeline.stats.llm,
            none=pipeline.stats.none,
        )
        return decisions

    async def backfill_embeddings(self, batch: int = 256) -> int:
        """Embed labelled transactions that have no vector yet (enables kNN)."""
        if not self.gateway:
            return 0
        total = 0
        while True:
            stmt = (
                select(Transaction)
                .where(Transaction.user_id == self.user_id, Transaction.embedding.is_(None))
                .limit(batch)
            )
            txns = list((await self.s.execute(stmt)).unique().scalars())
            if not txns:
                return total
            vectors = await self.gateway.embed(
                [embedding_text(t.merchant_norm, t.description_raw) for t in txns], ctx=self.ctx
            )
            for t, v in zip(txns, vectors, strict=True):
                t.embedding = v
            await self.s.flush()
            total += len(txns)


def _maybe_uuid(key: str) -> uuid.UUID:
    try:
        return uuid.UUID(key)
    except ValueError:
        return uuid.UUID(int=0)
