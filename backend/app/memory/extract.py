"""Background memory extraction: recent chat turns -> durable memories (deduped on write)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from app.core.logging import get_logger
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway, LLMUnavailableError, StructuredOutputError
from app.memory.store import PgMemoryStore
from app.prompts import render_prompt
from app.schemas.memory import MemoryCandidate, MemoryExtraction

log = get_logger(__name__)

MAX_MESSAGES = 12
MAX_CHARS_PER_MESSAGE = 1500


class MemoryExtractor:
    def __init__(self, gateway: LLMGateway, store: PgMemoryStore) -> None:
        self.gateway = gateway
        self.store = store

    async def candidates(
        self, user_id: uuid.UUID, messages: Sequence[dict[str, Any]]
    ) -> list[MemoryCandidate]:
        recent = [
            {"role": m["role"], "content": str(m.get("content", ""))[:MAX_CHARS_PER_MESSAGE]}
            for m in list(messages)[-MAX_MESSAGES:]
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        if not any(m["role"] == "user" for m in recent):
            return []
        prompt = render_prompt(
            "memory/extract", messages=recent, existing=await self.store.contents(user_id)
        )
        try:
            result = await self.gateway.structured(
                "memory_extraction",
                [{"role": "user", "content": prompt}],
                MemoryExtraction,
                ctx=CallContext(user_id=user_id, agent="memory_extraction"),
                temperature=0.0,
            )
        except (LLMUnavailableError, StructuredOutputError) as exc:
            log.warning("memory.extraction_failed", error=str(exc)[:200])
            return []
        return result.memories

    async def run(
        self, user_id: uuid.UUID, messages: Sequence[dict[str, Any]], thread_id: str | None
    ) -> int:
        found = await self.candidates(user_id, messages)
        created = await self.store.add(user_id, found, source_thread=thread_id)
        return len(created)
