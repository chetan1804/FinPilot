"""Shared fixtures. Integration fixtures start Postgres (pgvector) and Redis with testcontainers."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import date
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import text

from app.core.settings import Settings
from app.db.session import Database
from app.scripts.seed import seed_family, seed_fund_data, seed_persona
from app.scripts.synthetic import PERSONAS

os.environ.setdefault("FINPILOT_TODAY", "2026-12-10")


@pytest.fixture(scope="session")
def pg_container() -> Iterator[Any]:
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer(
        "pgvector/pgvector:pg16", username="finpilot", password="finpilot", dbname="finpilot"
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def redis_container() -> Iterator[Any]:
    from testcontainers.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as r:
        yield r


@pytest.fixture(scope="session")
def settings(pg_container: Any, redis_container: Any) -> Settings:
    host = pg_container.get_container_host_ip()
    port = pg_container.get_exposed_port(5432)
    rhost = redis_container.get_container_host_ip()
    rport = redis_container.get_exposed_port(6379)
    s = Settings(
        env="test",
        log_json=False,
        log_level="WARNING",
        database_url=f"postgresql+asyncpg://finpilot_app:app_pw@{host}:{port}/finpilot",
        database_readonly_url=f"postgresql+asyncpg://finpilot_readonly:ro_pw@{host}:{port}/finpilot",
        database_admin_url=f"postgresql+asyncpg://finpilot:finpilot@{host}:{port}/finpilot",
        redis_url=f"redis://{rhost}:{rport}/0",
        jwt_secret="test-secret-test-secret-test-secret-0123",
        rate_limit_default=1000,
        rate_limit_chat=1000,
        rate_limit_login=1000,  # the demo users log in from many tests; limits tested on their own
        rate_limit_register=1000,
        guardrail_llm_mode="off",  # no model calls from the guard in API tests (tested separately)
    )
    from app.scripts.bootstrap_db import bootstrap

    bootstrap(s)
    return s


@pytest.fixture(scope="session")
async def app(settings: Settings) -> AsyncIterator[Any]:
    from app.main import create_app

    application = create_app(settings)
    async with LifespanManager(application):
        yield application


@pytest.fixture
async def client(app: Any) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


_counter = iter(range(1, 1_000_000))


async def register_and_login(client: httpx.AsyncClient, name: str = "user") -> dict[str, str]:
    email = f"{name}{next(_counter)}@example.com"
    password = "s3cure-password!"
    r = await client.post(
        "/auth/register", json={"email": email, "password": password, "display_name": name}
    )
    assert r.status_code == 201, r.text
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    tokens = r.json()
    return {
        "email": email,
        "password": password,
        "access": tokens["access_token"],
        "refresh": tokens["refresh_token"],
        "Authorization": f"Bearer {tokens['access_token']}",
    }


@pytest.fixture
async def user(client: httpx.AsyncClient) -> dict[str, str]:
    return await register_and_login(client, "alice")


@pytest.fixture
def auth(user: dict[str, str]) -> dict[str, str]:
    return {"Authorization": user["Authorization"]}


@pytest.fixture(scope="session")
async def seeded(settings: Settings) -> dict[str, uuid.UUID]:
    db = Database(settings)
    ids: dict[str, uuid.UUID] = {}
    try:
        async with db.session() as s:
            for p in PERSONAS:
                await s.execute(text("DELETE FROM users WHERE email = :e"), {"e": p.email})
        await seed_fund_data(db, date(2026, 11, 30))
        for p in PERSONAS:
            await seed_persona(db, p, date(2026, 11, 30))
        await seed_family(db)
        async with db.session() as s:
            for p in PERSONAS:
                ids[p.key] = (
                    await s.execute(text("SELECT id FROM users WHERE email=:e"), {"e": p.email})
                ).scalar_one()
    finally:
        await db.dispose()
    return ids
