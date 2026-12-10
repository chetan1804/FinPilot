"""Text-to-SQL: question -> validated SELECT -> read-only execution, with self-correction.

Pipeline (ADR-0004): retrieve schema + similar examples, ask the analysis model for SQL
(structured output), validate statically, execute on the read-only role under RLS with a
statement timeout. Validation or execution errors are fed back to the model up to
``max_retries`` times.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import structlog
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import today
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway
from app.prompts import render_prompt
from app.sql.catalog import SchemaCatalog
from app.sql.executor import SqlExecutionError, SqlResult, execute_sql
from app.sql.validator import SqlValidationError, validate_sql

log = structlog.get_logger(__name__)

PROMPT_KEY = "sql/generate"


class SqlDraft(BaseModel):
    sql: str = Field(description="One PostgreSQL SELECT statement over the analytics views.")
    explanation: str = Field(description="One sentence on what the query computes.")


class TextToSqlError(RuntimeError):
    def __init__(self, message: str, attempts: list[SqlAttempt]) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass
class SqlAttempt:
    sql: str
    error: str | None = None
    error_code: str | None = None


@dataclass
class TextToSqlAnswer:
    question: str
    sql: str
    explanation: str
    result: SqlResult
    attempts: list[SqlAttempt] = field(default_factory=list)


class TextToSqlService:
    def __init__(
        self,
        gateway: LLMGateway,
        engine: AsyncEngine,
        catalog: SchemaCatalog,
        *,
        max_retries: int = 2,
        max_rows: int = 500,
        currency: str = "INR",
    ) -> None:
        self.gateway = gateway
        self.engine = engine
        self.catalog = catalog
        self.max_retries = max_retries
        self.max_rows = max_rows
        self.currency = currency

    async def run_sql(self, user_id: uuid.UUID, sql: str) -> SqlResult:
        """Validate and execute caller-supplied SQL (no LLM)."""
        return await execute_sql(
            self.engine, user_id, validate_sql(sql, self.max_rows, today=today())
        )

    async def answer(
        self, user_id: uuid.UUID, question: str, ctx: CallContext | None = None
    ) -> TextToSqlAnswer:
        ctx = (ctx or CallContext(user_id=user_id)).child("text_to_sql")
        examples = await self.catalog.relevant_examples(question, self.gateway)
        attempts: list[SqlAttempt] = []
        previous_sql: str | None = None
        error: str | None = None
        for _ in range(self.max_retries + 1):
            prompt = render_prompt(
                PROMPT_KEY,
                today=today().isoformat(),
                currency=self.currency,
                schema=self.catalog.schema_text(),
                examples=examples,
                question=question,
                previous_sql=previous_sql,
                error=error,
            )
            draft = await self.gateway.structured(
                "analysis",
                [{"role": "user", "content": prompt}],
                SqlDraft,
                ctx=ctx,
                temperature=0.0,
            )
            attempt = SqlAttempt(sql=draft.sql)
            attempts.append(attempt)
            try:
                validated = validate_sql(draft.sql, self.max_rows, today=today())
                result = await execute_sql(self.engine, user_id, validated)
            except (SqlValidationError, SqlExecutionError) as exc:
                attempt.error, attempt.error_code = str(exc), exc.code
                log.info("text_to_sql.retry", code=exc.code, error=str(exc)[:200])
                previous_sql, error = draft.sql, str(exc)
                continue
            return TextToSqlAnswer(question, validated.sql, draft.explanation, result, attempts)
        raise TextToSqlError(
            f"could not produce a valid query after {len(attempts)} attempts: {error}", attempts
        )
