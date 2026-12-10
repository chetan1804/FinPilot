"""LangGraph Postgres checkpointer in its own schema (``langgraph``).

Tables are created once by the admin role (``setup_checkpointer``, called from bootstrap_db);
the app role only gets DML on them. Checkpoint rows carry no ``user_id``, so thread ownership is
enforced one level up: every access first loads the thread from the RLS-protected ``threads``
table.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url

SCHEMA = "langgraph"


def libpq_dsn(sqlalchemy_url: str) -> str:
    """postgresql+asyncpg://… -> postgresql://… (psycopg wants a plain libpq URL)."""
    url = make_url(sqlalchemy_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


async def setup_checkpointer(admin_url: str, app_role: str) -> None:
    if not app_role.replace("_", "").isalnum():
        raise ValueError(f"unsafe role name {app_role!r}")
    async with await AsyncConnection.connect(libpq_dsn(admin_url), autocommit=True) as conn:
        await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        await conn.execute(f"SET search_path TO {SCHEMA}")
        saver = AsyncPostgresSaver(conn)  # type: ignore[arg-type]
        await saver.setup()
        await conn.execute(f'GRANT USAGE ON SCHEMA {SCHEMA} TO "{app_role}"')
        await conn.execute(
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {SCHEMA} TO "{app_role}"'
        )
        await conn.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {SCHEMA} "
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{app_role}"'
        )


@asynccontextmanager
async def open_checkpointer(app_url: str, max_size: int = 10) -> AsyncIterator[AsyncPostgresSaver]:
    pool: AsyncConnectionPool = AsyncConnectionPool(
        libpq_dsn(app_url),
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": f"-c search_path={SCHEMA}",
        },
    )
    await pool.open()
    try:
        yield AsyncPostgresSaver(pool)  # type: ignore[arg-type]
    finally:
        await pool.close()
