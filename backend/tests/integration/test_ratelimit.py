from __future__ import annotations

import uuid

import pytest
from redis.asyncio import Redis

from app.core.errors import RateLimitedError
from app.core.ratelimit import RateLimiter
from app.core.settings import Settings

pytestmark = pytest.mark.integration


async def test_sliding_window_limits(settings: Settings) -> None:
    redis = Redis.from_url(str(settings.redis_url))
    try:
        limiter = RateLimiter(redis, window_seconds=60)
        subject = uuid.uuid4().hex
        for _ in range(3):
            await limiter.hit(subject, "test", limit=3)
        with pytest.raises(RateLimitedError):
            await limiter.hit(subject, "test", limit=3)
        await limiter.hit(uuid.uuid4().hex, "test", limit=3)  # other users unaffected
    finally:
        await redis.aclose()
