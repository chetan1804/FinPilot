from __future__ import annotations

from typing import Any

import pytest

from app.rag.rerank import FastEmbedReranker, NoReranker, build_reranker


class _Model:
    def rerank(self, query: str, passages: list[str]) -> list[float]:
        return [float(len(p)) for p in passages]


async def test_load_failure_disables_reranker_without_retrying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def boom(self: Any) -> Any:
        nonlocal calls
        calls += 1
        raise ValueError("Could not load model")

    monkeypatch.setattr(FastEmbedReranker, "_model", property(boom))
    r = FastEmbedReranker()
    assert await r.scores("q", ["a", "b"]) is None
    assert await r.scores("q", ["a", "b"]) is None
    assert calls == 1 and r.unavailable and "Could not load" in r.unavailable


async def test_scores_when_model_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FastEmbedReranker, "_model", property(lambda self: _Model()))
    r = FastEmbedReranker()
    assert await r.scores("q", ["a", "bbb"]) == [1.0, 3.0]
    assert await r.scores("q", []) == []


def test_build_reranker() -> None:
    assert isinstance(build_reranker("none"), NoReranker)
    r = build_reranker("fastembed", "BAAI/bge-reranker-base")
    assert isinstance(r, FastEmbedReranker) and r.model_name == "BAAI/bge-reranker-base"
