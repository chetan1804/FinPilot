"""Async engines and sessions.

Every session that touches user data runs inside a transaction that first executes
``set_config('app.user_id', <uuid>, true)``. RLS policies compare against that setting, so a
session without it sees no user rows (fail closed).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.settings import Settings


class Database:
    """Holds the app engine (RLS-subject role) and the read-only Text-to-SQL engine."""

    def __init__(self, settings: Settings) -> None:
        connect_args = {
            "server_settings": {
                "statement_timeout": str(settings.db_statement_timeout_ms),
                "application_name": "finpilot",
            }
        }
        self.engine: AsyncEngine = create_async_engine(
            str(settings.database_url),
            pool_size=settings.db_pool_size,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        self.readonly_engine: AsyncEngine = create_async_engine(
            str(settings.database_readonly_url),
            pool_size=max(2, settings.db_pool_size // 2),
            pool_pre_ping=True,
            connect_args={
                "server_settings": {
                    "default_transaction_read_only": "on",
                    "application_name": "finpilot-sql",
                }
            },
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self, user_id: uuid.UUID | None = None) -> AsyncIterator[AsyncSession]:
        """A unit of work. Commits on success, rolls back on error."""
        async with self._sessions() as session, session.begin():
            if user_id is not None:
                await set_user_context(session, user_id)
            yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
        await self.readonly_engine.dispose()


async def set_user_context(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
    )
