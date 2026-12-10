from __future__ import annotations

from collections.abc import Sequence

from app.db.models import CategorySource
from app.ml.categorizer import (
    CategorizeInput,
    FewShot,
    HybridCategorizer,
    KnnStage,
    LlmStage,
    Neighbor,
    RuleStage,
    compile_rules,
)

RULES = compile_rules(
    [
        (r"\bswiggy\b", "Food & Dining", 50, "system"),
        (r"\bsalary\b", "Salary", 10, "system"),
        (r"\bswiggy\b", "Groceries", 50, "user"),  # user rule wins the tie
    ]
)


def item(key: str, desc: str, amount: float = -100.0) -> CategorizeInput:
    return CategorizeInput(key, desc, desc.lower(), amount)


def test_rule_stage_user_rule_wins() -> None:
    d = RuleStage(RULES).classify(item("1", "UPI SWIGGY"))
    assert d is not None
    assert d.category == "Groceries"
    assert d.source == CategorySource.RULE


def test_income_rule_ignored_for_debits() -> None:
    assert RuleStage(RULES).classify(item("1", "salary advance repayment", -5000)) is None
    assert RuleStage(RULES).classify(item("2", "NEFT SALARY", 5000)) is not None


def test_knn_vote_weights_corrections() -> None:
    neighbors = [
        Neighbor("Transport", 0.1),
        Neighbor("Transport", 0.12),
        Neighbor("Food & Dining", 0.1, True),
    ]
    category, share, nearest = KnnStage.vote(neighbors)
    assert category == "Food & Dining"
    assert 0.5 < share < 1
    assert nearest == 0.1


async def test_pipeline_falls_through_stages() -> None:
    async def search(items: Sequence[CategorizeInput], k: int) -> list[list[Neighbor]]:
        return [
            [Neighbor("Transport", 0.05)] * 3 if "ola" in i.description.lower() else []
            for i in items
        ]

    async def llm(
        item: CategorizeInput, categories: Sequence[str], examples: Sequence[FewShot]
    ) -> tuple[str | None, float, str]:
        if "cult" in item.description.lower():
            return "Health", 0.9, "gym membership"
        return "Nope", 0.9, "x"

    async def few_shots(item: CategorizeInput) -> list[FewShot]:
        return []

    pipe = HybridCategorizer(
        RuleStage(RULES),
        KnnStage(search),
        LlmStage(llm, ["Health", "Transport", "Food & Dining"], few_shots),
    )
    out = await pipe.categorize(
        [
            item("a", "UPI SWIGGY"),
            item("b", "OLA CABS"),
            item("c", "CULT FIT"),
            item("d", "mystery"),
        ]
    )
    assert [d.source for d in out] == [
        CategorySource.RULE,
        CategorySource.KNN,
        CategorySource.LLM,
        CategorySource.NONE,
    ]
    assert out[2].category == "Health"
    assert out[3].category is None  # invented category rejected
    assert (pipe.stats.rule, pipe.stats.knn, pipe.stats.llm, pipe.stats.none) == (1, 1, 1, 1)


async def test_without_knn_or_llm_unmatched_is_none() -> None:
    out = await HybridCategorizer(RuleStage(RULES)).categorize([item("x", "unknown shop")])
    assert out[0].category is None
