"""Long-term memory: store (dedup, recall, RLS, soft delete, purge), extraction job, API."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from sqlalchemy import select, update

from app.core.settings import Settings
from app.db.models import Memory
from app.db.session import Database
from app.guardrails.pii import default_redactor
from app.llm.gateway import LLMGateway
from app.memory.extract import MemoryExtractor
from app.memory.store import WIPED, PgMemoryStore
from app.schemas.memory import MemoryCandidate
from app.workers.main import extract_memories
from tests.integration.test_rag import HashEmbedder

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


class FakeMemoryLLM(HashEmbedder):
    def __init__(self, *extractions: list[dict[str, str]]) -> None:
        super().__init__()
        self.extractions = list(extractions)
        self.prompts: list[str] = []

    async def structured(self, task: str, messages: list[dict[str, Any]], schema: Any,
                         **_: Any) -> Any:  # fmt: skip
        assert task == "memory_extraction"
        self.prompts.append(messages[0]["content"])
        return schema.model_validate({"memories": self.extractions.pop(0)})


def _store(db: Database, llm: HashEmbedder | None = None) -> PgMemoryStore:
    gw = cast(LLMGateway, llm or HashEmbedder())
    return PgMemoryStore(db, gw, default_redactor(), max_per_user=5)


async def _fresh_user(db: Database, settings: Settings) -> uuid.UUID:
    from app.db.models import User

    async with db.session() as s:
        user = User(
            email=f"mem-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", display_name="Mem"
        )
        s.add(user)
        await s.flush()
        return user.id


async def test_add_dedups_masks_and_recalls(db: Database, settings: Settings) -> None:
    uid = await _fresh_user(db, settings)
    store = _store(db)
    created = await store.add(
        uid,
        [
            MemoryCandidate(kind="fact", content="User's salary arrives on the 1st of each month"),
            MemoryCandidate(kind="fact", content="user's salary arrives on the 1st of each month"),
            MemoryCandidate(kind="merchant", content="Sharma Ji is the user's milk vendor"),
            MemoryCandidate(kind="fact", content="User's PAN is ABCPE1234F"),
        ],
        source_thread="t1",
    )
    assert [m.content for m in created] == [
        "User's salary arrives on the 1st of each month",
        "Sharma Ji is the user's milk vendor",
        "User's PAN is <IN_PAN>",
    ]
    again = await store.add(uid, [MemoryCandidate(kind="fact", content="User's PAN is ABCPE1234F")])
    assert again == []  # near-duplicate after masking
    recalled = await store.recall(uid, "when does my salary arrive each month")
    assert recalled[0] == "User's salary arrives on the 1st of each month"
    assert await store.recall(uid, "zzz qqq xxx") == []  # below the relevance floor


async def test_recall_falls_back_to_recent_without_embeddings(
    db: Database, settings: Settings
) -> None:
    uid = await _fresh_user(db, settings)
    store = _store(db)
    await store.add(uid, [MemoryCandidate(kind="goal", content="User is saving for a bike")])
    offline = PgMemoryStore(db, cast(LLMGateway, HashEmbedder(fail=True)))
    assert await offline.recall(uid, "anything") == ["User is saving for a bike"]
    stored = await offline.add(uid, [MemoryCandidate(kind="fact", content="Pays rent by UPI")])
    assert stored and stored[0].embedding is None


async def test_limit_isolation_delete_and_purge(db: Database, settings: Settings) -> None:
    a, b = await _fresh_user(db, settings), await _fresh_user(db, settings)
    store = _store(db)
    created = await store.add(
        a, [MemoryCandidate(kind="fact", content=f"Distinct fact number {w}") for w in
            ["alpha one", "bravo two", "charlie three", "delta four", "echo five", "fox six"]],
    )  # fmt: skip
    assert len(created) == 5  # max_per_user
    assert await store.list_for_user(b) == []
    async with db.session(b) as s:  # RLS: b cannot see a's rows even without the filter
        assert list(await s.scalars(select(Memory.id))) == []
    assert await store.delete(b, created[0].id) == 0
    assert await store.delete(a, created[0].id) == 1
    async with db.session(a) as s:
        row = await s.get(Memory, created[0].id)
        assert row is not None and row.content == WIPED and row.embedding is None
    assert len(await store.list_for_user(a)) == 4
    assert await store.delete(a) == 4 and await store.list_for_user(a) == []
    assert await store.purge(a, retention_days=7) == 0
    async with db.session(a) as s:
        await s.execute(update(Memory).values(deleted_at=datetime.now(UTC) - timedelta(days=8)))
    assert await store.purge(a, retention_days=7) == 5


async def test_extractor_and_worker_job(db: Database, settings: Settings) -> None:
    uid = await _fresh_user(db, settings)
    llm = FakeMemoryLLM(
        [{"kind": "preference", "content": "User prefers monthly averages over totals"}],
        [{"kind": "preference", "content": "User prefers monthly averages over totals"}],
    )
    store = _store(db, llm)
    messages = [
        {"role": "user", "content": "Always show me monthly averages, not totals."},
        {"role": "assistant", "content": "Got it — your food average is ₹7,300/month."},
    ]

    class Graph:
        async def aget_state(self, config: Any) -> Any:
            return type("S", (), {"values": {"messages": messages}})()

    class Redis:
        def __init__(self) -> None:
            self.kv: dict[str, Any] = {}

        async def get(self, k: str) -> Any:
            return self.kv.get(k)

        async def set(self, k: str, v: Any, ex: int | None = None) -> None:
            self.kv[k] = v

    ctx: dict[str, Any] = {"graph": Graph(), "redis": Redis(), "gateway": llm, "memory": store}
    assert await extract_memories(ctx, str(uid), "thread-x") == 1
    assert "Always show me monthly averages" in llm.prompts[0]
    assert ctx["redis"].kv["fp:mem:done:thread-x"] == 2
    assert await extract_memories(ctx, str(uid), "thread-x") == 0  # nothing new
    messages.append({"role": "user", "content": "And remember averages please."})
    assert await extract_memories(ctx, str(uid), "thread-x") == 0  # extracted again, deduped
    assert "User prefers monthly averages over totals" in llm.prompts[1]  # known memories
    assert await MemoryExtractor(cast(LLMGateway, llm), store).candidates(uid, []) == []


@pytest.fixture
def memory_store(app: Any) -> Iterator[PgMemoryStore]:
    saved = app.state.memory
    app.state.memory = PgMemoryStore(app.state.db, cast(LLMGateway, HashEmbedder()))
    yield app.state.memory
    app.state.memory = saved


async def test_memories_api(
    client: httpx.AsyncClient, auth: dict[str, str], memory_store: PgMemoryStore
) -> None:
    r = await client.post(
        "/memories", json={"kind": "goal", "content": "Saving for a bike by June"}, headers=auth
    )
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    dup = await client.post("/memories", json={"content": "saving for a bike by june"},
                            headers=auth)  # fmt: skip
    assert dup.status_code == 422
    listed = (await client.get("/memories", headers=auth)).json()
    assert [m["content"] for m in listed] == ["Saving for a bike by June"]
    assert (await client.delete(f"/memories/{mid}", headers=auth)).status_code == 204
    assert (await client.delete(f"/memories/{mid}", headers=auth)).status_code == 404
    assert (await client.get("/memories", headers=auth)).json() == []
    await client.post("/memories", json={"content": "Pays rent by UPI"}, headers=auth)
    assert (await client.delete("/memories", headers=auth)).status_code == 204
    assert (await client.get("/memories", headers=auth)).json() == []
    assert (await client.get("/memories")).status_code == 401
