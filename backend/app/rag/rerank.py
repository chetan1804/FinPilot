"""Rerankers: a cross-encoder scores (query, passage) pairs jointly, which is more precise than
the bi-encoder similarity used for recall. Configurable (settings.rerank_provider):

* ``fastembed``: local ONNX cross-encoder (default ``Xenova/ms-marco-MiniLM-L-6-v2``; set
  ``rerank_model=BAAI/bge-reranker-base`` for the larger BGE model). Runs on CPU in a thread.
* ``cohere``: Cohere Rerank through LiteLLM (needs COHERE_API_KEY).
* ``none``: keep the fused retrieval order.
"""

from __future__ import annotations

import asyncio
from functools import cached_property
from typing import Any, Protocol

import structlog

log = structlog.get_logger(__name__)


class Reranker(Protocol):
    name: str

    async def scores(self, query: str, passages: list[str]) -> list[float] | None: ...


class NoReranker:
    name = "none"

    async def scores(self, query: str, passages: list[str]) -> list[float] | None:
        return None


class FastEmbedReranker:
    name = "fastembed"

    def __init__(self, model: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        self.model_name = model
        self.unavailable: str | None = None  # set once the model fails to load

    @cached_property
    def _model(self) -> Any:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(model_name=self.model_name)

    def _score(self, query: str, passages: list[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, passages)]

    async def scores(self, query: str, passages: list[str]) -> list[float] | None:
        if not passages:
            return []
        if self.unavailable:
            return None
        try:
            await asyncio.to_thread(lambda: self._model)
        except Exception as exc:  # download failed (offline, auth): stop retrying for this process
            self.unavailable = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("rerank.unavailable", provider=self.name, error=self.unavailable)
            return None
        try:
            return await asyncio.to_thread(self._score, query, passages)
        except Exception as exc:  # runtime failure on this input: degrade to fused order
            log.warning("rerank.failed", provider=self.name, error=f"{type(exc).__name__}: {exc}")
            return None


class CohereReranker:
    name = "cohere"

    def __init__(self, model: str = "cohere/rerank-english-v3.0") -> None:
        self.model = model

    async def scores(self, query: str, passages: list[str]) -> list[float] | None:
        import litellm

        if not passages:
            return []
        try:
            resp = await litellm.arerank(model=self.model, query=query, documents=passages)
        except Exception as exc:
            log.warning("rerank.failed", provider=self.name, error=type(exc).__name__)
            return None
        out = [0.0] * len(passages)
        for item in resp.results:
            out[int(item["index"])] = float(item["relevance_score"])
        return out


def build_reranker(provider: str, model: str | None = None) -> Reranker:
    if provider == "fastembed":
        return FastEmbedReranker(model) if model else FastEmbedReranker()
    if provider == "cohere":
        return CohereReranker(model) if model else CohereReranker()
    return NoReranker()
