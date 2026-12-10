"""Database-level isolation: bypass the app's WHERE clauses and check RLS alone."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.settings import Settings

pytestmark = pytest.mark.integration


async def _count(engine_url: str, user_id: uuid.UUID | None, sql: str) -> int:
    engine = create_async_engine(engine_url)
    try:
        async with engine.connect() as conn, conn.begin():
            if user_id is not None:
                await conn.execute(
                    text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)}
                )
            return int((await conn.execute(text(sql))).scalar_one())
    finally:
        await engine.dispose()


async def test_app_role_fails_closed_without_context(
    settings: Settings, seeded: dict[str, uuid.UUID]
) -> None:
    assert await _count(str(settings.database_url), None, "SELECT count(*) FROM transactions") == 0


async def test_app_role_sees_only_own_rows(
    settings: Settings, seeded: dict[str, uuid.UUID]
) -> None:
    total_asha = await _count(
        str(settings.database_url), seeded["asha"], "SELECT count(*) FROM transactions"
    )
    assert total_asha > 500
    other = await _count(
        str(settings.database_url),
        seeded["asha"],
        f"SELECT count(*) FROM transactions WHERE user_id = '{seeded['rohan']}'",
    )
    assert other == 0


async def test_cannot_insert_for_another_user(
    settings: Settings, seeded: dict[str, uuid.UUID]
) -> None:
    engine = create_async_engine(str(settings.database_url))
    try:
        with pytest.raises(DBAPIError, match="row-level security"):
            async with engine.connect() as conn, conn.begin():
                await conn.execute(
                    text("SELECT set_config('app.user_id', :u, true)"), {"u": str(seeded["asha"])}
                )
                await conn.execute(
                    text(
                        "INSERT INTO accounts "
                        "(id, user_id, name, account_type, currency, created_at) "
                        "VALUES (gen_random_uuid(), :other, 'evil', 'savings', 'INR', now())"
                    ),
                    {"other": str(seeded["rohan"])},
                )
    finally:
        await engine.dispose()


async def test_readonly_role_views_are_scoped(
    settings: Settings, seeded: dict[str, uuid.UUID]
) -> None:
    url = str(settings.database_readonly_url)
    asha = await _count(url, seeded["asha"], "SELECT count(*) FROM analytics.v_transactions")
    rohan = await _count(url, seeded["rohan"], "SELECT count(*) FROM analytics.v_transactions")
    assert asha > 0 and rohan > 0 and asha != rohan
    assert await _count(url, None, "SELECT count(*) FROM analytics.v_transactions") == 0


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM users",
        "SELECT count(*) FROM refresh_tokens",
        "SELECT count(*) FROM memories",
        "SELECT count(*) FROM llm_calls",
    ],
)
async def test_readonly_role_cannot_read_sensitive_tables(
    settings: Settings, seeded: dict[str, uuid.UUID], sql: str
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        await _count(str(settings.database_readonly_url), seeded["asha"], sql)


async def test_readonly_role_cannot_write(settings: Settings, seeded: dict[str, uuid.UUID]) -> None:
    with pytest.raises(DBAPIError):
        await _count(
            str(settings.database_readonly_url),
            seeded["asha"],
            "WITH d AS (DELETE FROM transactions RETURNING 1) SELECT count(*) FROM d",
        )
