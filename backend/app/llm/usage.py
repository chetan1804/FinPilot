"""Persist LLM usage to `llm_calls` (source of truth for the admin cost page)."""

from __future__ import annotations

from app.db.models import LlmCall
from app.db.session import Database
from app.llm.gateway import UsageRecord


class DbUsageSink:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def record(self, record: UsageRecord) -> None:
        async with self.db.session(record.ctx.user_id) as s:
            s.add(
                LlmCall(
                    user_id=record.ctx.user_id,
                    thread_id=record.ctx.thread_id,
                    request_id=record.ctx.request_id,
                    task=record.task,
                    agent=record.ctx.agent,
                    model=record.model,
                    prompt_tokens=record.prompt_tokens,
                    completion_tokens=record.completion_tokens,
                    cost_usd=record.cost_usd,
                    latency_ms=record.latency_ms,
                    cache_hit=record.cache_hit,
                    success=record.success,
                    error=record.error,
                )
            )
