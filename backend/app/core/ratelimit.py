"""Redis sliding-window rate limiter (per user, per route class; per email for login)."""

from __future__ import annotations

import time
import uuid

from redis.asyncio import Redis

from app.core.errors import RateLimitedError

_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, oldest[2] or now}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


class RateLimiter:
    def __init__(self, redis: Redis, window_seconds: int) -> None:
        self.redis = redis
        self.window_ms = window_seconds * 1000
        self._script = redis.register_script(_LUA)

    async def hit(
        self, subject: str, bucket: str, limit: int, window_seconds: int | None = None
    ) -> None:
        now = int(time.time() * 1000)
        window = window_seconds * 1000 if window_seconds is not None else self.window_ms
        allowed, oldest = await self._script(
            keys=[f"rl:{bucket}:{subject}"],
            args=[now, window, limit, f"{now}-{uuid.uuid4().hex[:8]}"],
        )
        if not int(allowed):
            retry = max(1, (int(float(oldest)) + window - now) // 1000)
            raise RateLimitedError(f"rate limit exceeded; retry in {retry}s")
