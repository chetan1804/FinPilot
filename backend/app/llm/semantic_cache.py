"""Semantic answer cache (ARCHITECTURE §6).

Key space: ``fp:sc:{user_id}:{task}:{data_version}``. A Redis list holds recent entries
(question, unit-norm embedding, answer payload). Lookup embeds the normalised question and
returns the best entry with cosine similarity >= threshold. Because ``data_version`` is bumped on
every write, a data change moves the user to a fresh key: stale answers are never served and the
old list simply expires.

Only final answers of read-only turns should be stored; the caller enforces that.
"""

from __future__ import annotations

import base64
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import structlog
from redis.asyncio import Redis

from app.observability.metrics import CACHE_LOOKUPS

log = structlog.get_logger(__name__)

DEFAULT_THRESHOLD = 0.95
DEFAULT_TTL_S = 24 * 3600
MAX_ENTRIES = 200

_SPACES = re.compile(r"\s+")
_TRAILING = re.compile(r"[?!.\s]+$")


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def normalize_question(question: str) -> str:
    return _TRAILING.sub("", _SPACES.sub(" ", question.strip().lower()))


@dataclass
class CacheHit:
    question: str
    similarity: float
    payload: dict[str, Any]
    age_s: float


def _encode(vector: np.ndarray) -> str:
    return base64.b64encode(vector.astype(np.float32).tobytes()).decode("ascii")


def _decode(blob: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(blob), dtype=np.float32)


def _unit(values: list[float]) -> np.ndarray:
    v = np.asarray(values, dtype=np.float32)
    norm = float(np.linalg.norm(v))
    return v / norm if norm else v


class SemanticCache:
    def __init__(
        self,
        redis: Redis,
        embedder: Embedder,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        ttl_s: int = DEFAULT_TTL_S,
        max_entries: int = MAX_ENTRIES,
        enabled: bool = True,
    ) -> None:
        self.redis = redis
        self.embedder = embedder
        self.threshold = threshold
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self.enabled = enabled

    @staticmethod
    def key(user_id: uuid.UUID, task: str, data_version: int | str) -> str:
        return f"fp:sc:{user_id}:{task}:{data_version}"

    async def _vector(self, question: str) -> np.ndarray:
        (vec,) = await self.embedder.embed([f"search_query: {normalize_question(question)}"])
        return _unit(vec)

    async def lookup(
        self, user_id: uuid.UUID, task: str, data_version: int | str, question: str
    ) -> CacheHit | None:
        if not self.enabled:
            return None
        try:
            raw = await self.redis.lrange(self.key(user_id, task, data_version), 0, -1)  # type: ignore[misc]
            if not raw:
                CACHE_LOOKUPS.labels("miss").inc()
                return None
            query = await self._vector(question)
        except Exception as exc:  # the cache must never break a request
            log.warning("semantic_cache.lookup_failed", error=type(exc).__name__)
            CACHE_LOOKUPS.labels("error").inc()
            return None
        best: tuple[float, dict[str, Any]] | None = None
        for item in raw:
            entry = json.loads(item)
            vec = _decode(entry["v"])
            if vec.shape != query.shape:
                continue
            sim = float(vec @ query)
            if best is None or sim > best[0]:
                best = (sim, entry)
        if best is None or best[0] < self.threshold:
            CACHE_LOOKUPS.labels("miss").inc()
            return None
        CACHE_LOOKUPS.labels("hit").inc()
        sim, entry = best
        return CacheHit(entry["q"], round(sim, 4), entry["p"], time.time() - entry["t"])

    async def store(
        self,
        user_id: uuid.UUID,
        task: str,
        data_version: int | str,
        question: str,
        payload: dict[str, Any],
    ) -> bool:
        if not self.enabled:
            return False
        try:
            vector = await self._vector(question)
            entry = json.dumps(
                {
                    "q": normalize_question(question),
                    "v": _encode(vector),
                    "p": payload,
                    "t": time.time(),
                },
                default=str,
            )
            key = self.key(user_id, task, data_version)
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.lpush(key, entry)
                pipe.ltrim(key, 0, self.max_entries - 1)
                pipe.expire(key, self.ttl_s)
                await pipe.execute()
        except Exception as exc:
            log.warning("semantic_cache.store_failed", error=type(exc).__name__)
            return False
        return True
