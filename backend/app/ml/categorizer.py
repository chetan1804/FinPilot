"""Hybrid transaction categoriser: rules -> embedding kNN -> LLM fallback (ADR-0007).

The pipeline is pure orchestration over three pluggable stages so each can be evaluated alone:

* `RuleStage`   — regex rules over the normalised merchant + narration (system + user rules).
* `KnnStage`    — distance-weighted vote over the user's labelled history (corrections x3).
* `LlmStage`    — structured-output LLM call with few-shot examples from the user's corrections.

A stage "accepts" when its confidence clears its threshold; otherwise the next stage runs.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from app.db.models import CategorySource


@dataclass(frozen=True)
class CategorizeInput:
    key: str  # caller's id for the item (transaction id or eval case id)
    description: str
    merchant: str
    amount: float  # signed


@dataclass(frozen=True)
class CategoryDecision:
    key: str
    category: str | None
    confidence: float
    source: CategorySource
    reason: str


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    category: str
    priority: int
    origin: str = "system"


@dataclass(frozen=True)
class Neighbor:
    category: str
    distance: float  # cosine distance in [0, 2]
    is_correction: bool = False


@dataclass(frozen=True)
class FewShot:
    description: str
    category: str


class NeighborSearch(Protocol):
    async def __call__(self, items: Sequence[CategorizeInput], k: int) -> list[list[Neighbor]]: ...


class LlmClassifier(Protocol):
    async def __call__(
        self, item: CategorizeInput, categories: Sequence[str], examples: Sequence[FewShot]
    ) -> tuple[str | None, float, str]: ...


# ----------------------------------------------------------------------------- stages


def compile_rules(raw: Sequence[tuple[str, str, int, str]]) -> list[Rule]:
    rules = [Rule(re.compile(p, re.I), c, prio, origin) for p, c, prio, origin in raw]
    # user rules beat system rules at equal priority
    return sorted(rules, key=lambda r: (r.priority, r.origin != "user"))


class RuleStage:
    def __init__(self, rules: Sequence[Rule]) -> None:
        self.rules = list(rules)

    def classify(self, item: CategorizeInput) -> CategoryDecision | None:
        text = f"{item.merchant} {item.description}".lower()
        for rule in self.rules:
            if rule.pattern.search(text):
                # Income rules only for credits, expense rules only for debits.
                if rule.category in INCOME_CATEGORIES and item.amount < 0:
                    continue
                if rule.category not in INCOME_CATEGORIES | BIDIRECTIONAL and item.amount > 0:
                    continue
                return CategoryDecision(
                    item.key,
                    rule.category,
                    1.0,
                    CategorySource.RULE,
                    f"{rule.origin} rule /{rule.pattern.pattern[:40]}/",
                )
        return None


INCOME_CATEGORIES = frozenset({"Salary", "Interest", "Refunds", "Other Income"})
BIDIRECTIONAL = frozenset({"Credit Card Payment", "Transfers", "Investments"})


@dataclass
class KnnStage:
    search: NeighborSearch
    k: int = 5
    min_vote_share: float = 0.6
    max_distance: float = 0.12  # calibrated: evals/categorization/calibrate.py
    correction_weight: float = 3.0

    @staticmethod
    def vote(
        neighbors: Sequence[Neighbor], correction_weight: float = 3.0
    ) -> tuple[str | None, float, float]:
        """Return (category, vote share, nearest distance)."""
        if not neighbors:
            return None, 0.0, 2.0
        scores: dict[str, float] = defaultdict(float)
        for n in neighbors:
            w = 1.0 / (n.distance + 0.05)
            if n.is_correction:
                w *= correction_weight
            scores[n.category] += w
        best = max(scores, key=lambda c: scores[c])
        return best, scores[best] / sum(scores.values()), min(n.distance for n in neighbors)

    async def classify(self, items: Sequence[CategorizeInput]) -> list[CategoryDecision | None]:
        if not items:
            return []
        all_neighbors = await self.search(items, self.k)
        out: list[CategoryDecision | None] = []
        for item, neighbors in zip(items, all_neighbors, strict=True):
            category, share, nearest = self.vote(neighbors, self.correction_weight)
            if category and share >= self.min_vote_share and nearest <= self.max_distance:
                confidence = round(share * (1 - nearest / 2), 3)
                out.append(
                    CategoryDecision(
                        item.key,
                        category,
                        confidence,
                        CategorySource.KNN,
                        f"{len(neighbors)} similar past transactions, "
                        f"{share:.0%} agree (nearest d={nearest:.2f})",
                    )
                )
            else:
                out.append(None)
        return out


@dataclass
class LlmStage:
    classify_fn: LlmClassifier
    categories: Sequence[str]
    examples_for: Callable[[CategorizeInput], Awaitable[Sequence[FewShot]]]
    min_confidence: float = 0.5

    async def classify(self, item: CategorizeInput) -> CategoryDecision:
        examples = await self.examples_for(item)
        category, confidence, reason = await self.classify_fn(item, self.categories, examples)
        if category not in self.categories or confidence < self.min_confidence:
            return CategoryDecision(
                item.key,
                None,
                confidence,
                CategorySource.NONE,
                f"low-confidence LLM answer: {reason}"[:200],
            )
        return CategoryDecision(item.key, category, confidence, CategorySource.LLM, reason[:200])


# ----------------------------------------------------------------------------- pipeline


@dataclass
class StageStats:
    rule: int = 0
    knn: int = 0
    llm: int = 0
    none: int = 0

    def record(self, source: CategorySource) -> None:
        attr = source.value if source.value in ("rule", "knn", "llm") else "none"
        setattr(self, attr, getattr(self, attr) + 1)


@dataclass
class HybridCategorizer:
    rules: RuleStage
    knn: KnnStage | None = None
    llm: LlmStage | None = None
    stats: StageStats = field(default_factory=StageStats)

    async def categorize(self, items: Sequence[CategorizeInput]) -> list[CategoryDecision]:
        decisions: dict[str, CategoryDecision] = {}
        pending: list[CategorizeInput] = []
        for item in items:
            decision = self.rules.classify(item)
            if decision:
                decisions[item.key] = decision
            else:
                pending.append(item)

        if self.knn is not None and pending:
            knn_results = await self.knn.classify(pending)
            still: list[CategorizeInput] = []
            for item, decision in zip(pending, knn_results, strict=True):
                if decision:
                    decisions[item.key] = decision
                else:
                    still.append(item)
            pending = still

        for item in pending:
            if self.llm is not None:
                decisions[item.key] = await self.llm.classify(item)
            else:
                decisions[item.key] = CategoryDecision(
                    item.key, None, 0.0, CategorySource.NONE, "no rule or similar history"
                )
        ordered = [decisions[i.key] for i in items]
        for d in ordered:
            self.stats.record(d.source)
        return ordered


def new_key() -> str:
    return uuid.uuid4().hex
