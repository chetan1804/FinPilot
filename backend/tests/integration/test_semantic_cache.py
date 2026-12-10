"""Semantic cache against real Redis with a deterministic fake embedder."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator

import numpy as np
import pytest
from redis.asyncio import Redis

from app.core.settings import Settings
from app.llm.semantic_cache import SemanticCache, normalize_question

pytestmark = pytest.mark.integration


class BagOfWordsEmbedder:
    """Hashes words into 64 dims: paraphrases sharing words land close together."""

    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        out = []
        for t in texts:
            v = np.zeros(64)
            for w in t.split():
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1  # noqa: S324
            out.append(v.tolist())
        return out


class BrokenEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding service down")


@pytest.fixture
async def redis(settings: Settings) -> AsyncIterator[Redis]:
    client: Redis = Redis.from_url(str(settings.redis_url), decode_responses=True)
    yield client
    await client.aclose()


def test_normalize_question() -> None:
    assert normalize_question("  How much did I SPEND   last month?? ") == (
        "how much did i spend last month"
    )


async def test_hit_after_store_and_paraphrase(redis: Redis) -> None:
    cache = SemanticCache(redis, BagOfWordsEmbedder(), threshold=0.95)
    user = uuid.uuid4()
    assert await cache.lookup(user, "chat", 1, "how much did I spend last month") is None
    assert await cache.store(user, "chat", 1, "How much did I spend last month?", {"answer": "₹42"})
    hit = await cache.lookup(user, "chat", 1, "how much did i spend last month")
    assert hit is not None and hit.payload == {"answer": "₹42"} and hit.similarity >= 0.99
    assert await cache.lookup(user, "chat", 1, "list my subscriptions") is None


async def test_data_version_and_user_isolation(redis: Redis) -> None:
    cache = SemanticCache(redis, BagOfWordsEmbedder())
    user, other = uuid.uuid4(), uuid.uuid4()
    await cache.store(user, "chat", 5, "top merchants this year", {"answer": "a"})
    assert await cache.lookup(user, "chat", 6, "top merchants this year") is None
    assert await cache.lookup(other, "chat", 5, "top merchants this year") is None
    assert await cache.lookup(user, "other_task", 5, "top merchants this year") is None
    assert 0 < await redis.ttl(cache.key(user, "chat", 5)) <= cache.ttl_s


async def test_entries_are_capped(redis: Redis) -> None:
    cache = SemanticCache(redis, BagOfWordsEmbedder(), max_entries=3)
    user = uuid.uuid4()
    for i in range(5):
        await cache.store(user, "chat", 1, f"question number {i}", {"i": i})
    assert await redis.llen(cache.key(user, "chat", 1)) == 3  # type: ignore[misc]


async def test_failures_degrade_to_miss(redis: Redis) -> None:
    good = SemanticCache(redis, BagOfWordsEmbedder())
    user = uuid.uuid4()
    await good.store(user, "chat", 1, "spend on food", {"a": 1})
    broken = SemanticCache(redis, BrokenEmbedder())
    assert await broken.lookup(user, "chat", 1, "spend on food") is None
    assert await broken.store(user, "chat", 1, "x", {}) is False
    disabled = SemanticCache(redis, BagOfWordsEmbedder(), enabled=False)
    assert await disabled.lookup(user, "chat", 1, "spend on food") is None
