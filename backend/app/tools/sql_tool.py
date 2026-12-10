"""run_safe_sql: ad-hoc questions the typed tools cannot answer, via validated Text-to-SQL."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.services.text_to_sql import TextToSqlError, TextToSqlService
from app.sql.executor import SqlExecutionError
from app.sql.validator import SqlValidationError
from app.tools.base import Tool, ToolContext, ToolError

MAX_ROWS_TO_MODEL = 50


class SafeSqlArgs(BaseModel):
    question: str = Field(
        min_length=3,
        max_length=500,
        description="The analytical question in plain English; SQL is written for you.",
    )


class SafeSqlOut(BaseModel):
    question: str
    sql: str
    explanation: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    attempts: int


async def run_safe_sql(ctx: ToolContext, args: SafeSqlArgs) -> SafeSqlOut:
    service = ctx.services.get("text_to_sql")
    if not isinstance(service, TextToSqlService):
        raise ToolError("unavailable", "Text-to-SQL is not configured")
    try:
        answer = await service.answer(ctx.user_id, args.question, ctx.call)
    except TextToSqlError as exc:
        raise ToolError(
            "sql_failed",
            str(exc),
            hint="answer with the typed tools or say the data cannot answer it",
        ) from exc
    except (SqlValidationError, SqlExecutionError) as exc:
        raise ToolError("sql_failed", str(exc)) from exc
    rows = answer.result.rows[:MAX_ROWS_TO_MODEL]
    return SafeSqlOut(
        question=args.question,
        sql=answer.sql,
        explanation=answer.explanation,
        columns=answer.result.columns,
        rows=rows,
        row_count=answer.result.row_count,
        truncated=answer.result.truncated or answer.result.row_count > len(rows),
        attempts=len(answer.attempts),
    )


SQL_TOOLS: list[Tool] = [
    Tool(
        "run_safe_sql",
        "Answer an ad-hoc analytical question with a read-only SQL query over the user's data. "
        "Use only when no other tool fits (e.g. weekday patterns, custom ratios).",
        SafeSqlArgs,
        run_safe_sql,
        tags=frozenset({"analytics"}),
    ),
]
