"""Execute validated SQL on the read-only role, scoped to one user by RLS."""

from __future__ import annotations

import datetime as dt
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.sql.validator import ValidatedSql

STATEMENT_TIMEOUT_MS = 3000


class SqlExecutionError(RuntimeError):
    def __init__(self, message: str, code: str = "execution_error") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class SqlResult:
    sql: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float

    def as_records(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, r, strict=True)) for r in self.rows]


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    return value


async def execute_sql(
    engine: AsyncEngine,
    user_id: uuid.UUID,
    validated: ValidatedSql,
    timeout_ms: int = STATEMENT_TIMEOUT_MS,
) -> SqlResult:
    start = time.perf_counter()
    try:
        async with engine.connect() as conn, conn.begin():
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
            await conn.execute(
                text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
            )
            # driver-level execution: no bind-parameter parsing of the generated text
            result = await conn.exec_driver_sql(validated.sql)
            columns = list(result.keys())
            rows = [[jsonable(v) for v in row] for row in result.fetchall()]
    except DBAPIError as exc:
        message = str(exc.orig).splitlines()[0] if exc.orig is not None else str(exc)
        code = "timeout" if "statement timeout" in message else "execution_error"
        raise SqlExecutionError(message[:400], code) from exc
    elapsed = (time.perf_counter() - start) * 1000
    return SqlResult(
        sql=validated.sql,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=len(rows) >= validated.limit,
        elapsed_ms=round(elapsed, 1),
    )
