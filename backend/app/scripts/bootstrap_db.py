"""Create the database roles, extensions and schema.

Run as the owner/admin role (``DATABASE_ADMIN_URL``)::

    python -m app.scripts.bootstrap_db

1. Ensures the login roles used by the app (``DATABASE_URL``) and by Text-to-SQL
   (``DATABASE_READONLY_URL``) exist, with the passwords from those URLs.
2. Runs Alembic migrations to head (tables, RLS policies, analytics views, grants).
3. Creates the LangGraph checkpoint tables in the ``langgraph`` schema (app role gets DML).
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.agents.checkpointer import setup_checkpointer
from app.core.logging import configure_logging, get_logger
from app.core.settings import Settings, get_settings

log = get_logger(__name__)
BACKEND_DIR = Path(__file__).resolve().parents[2]


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


async def ensure_roles(settings: Settings) -> None:
    engine = create_async_engine(str(settings.database_admin_url), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            for dsn in (settings.database_url, settings.database_readonly_url):
                url = make_url(str(dsn))
                role, password = url.username, url.password
                if not role or not role.replace("_", "").isalnum():
                    raise ValueError(f"unsafe or missing role name in DSN: {role!r}")
                exists = await conn.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
                )
                pw = f" PASSWORD {_quote_literal(password)}" if password else ""
                verb = "ALTER" if exists else "CREATE"
                await conn.execute(text(f'{verb} ROLE "{role}" LOGIN{pw}'))
                log.info("db.role_ready", role=role, created=not exists)
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    finally:
        await engine.dispose()


def alembic_config(settings: Settings) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", str(settings.database_admin_url))
    cfg.attributes["configure_logger"] = False
    return cfg


def upgrade(settings: Settings) -> None:
    command.upgrade(alembic_config(settings), "head")


def bootstrap(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    asyncio.run(ensure_roles(settings))
    upgrade(settings)
    app_role = make_url(str(settings.database_url)).username or "finpilot_app"
    asyncio.run(setup_checkpointer(str(settings.database_admin_url), app_role))
    log.info("db.bootstrap_complete")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    bootstrap(settings)


if __name__ == "__main__":
    main()
