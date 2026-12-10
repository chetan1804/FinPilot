"""Safe Text-to-SQL endpoints (ADR-0004)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.deps import UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.errors import FinPilotError, ValidationFailedError
from app.llm.budget import CallContext, RequestBudget
from app.services.text_to_sql import TextToSqlError, TextToSqlService
from app.sql.executor import SqlExecutionError
from app.sql.validator import SqlValidationError

router = APIRouter(
    prefix="/sql",
    tags=["sql"],
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)


class ServiceUnavailableError(FinPilotError):
    code = "unavailable"
    status = 503


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class RunIn(BaseModel):
    sql: str = Field(min_length=1, max_length=6000)


class SqlAttemptOut(BaseModel):
    sql: str
    error: str | None
    error_code: str | None


class SqlAnswerOut(BaseModel):
    sql: str
    explanation: str | None = None
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float
    attempts: list[SqlAttemptOut] = Field(default_factory=list)


def _service(request: Request) -> TextToSqlService:
    service: TextToSqlService | None = request.app.state.text_to_sql
    if service is None:
        raise ServiceUnavailableError("Text-to-SQL is unavailable (analytics views not loaded)")
    return service


@router.post(
    "/ask",
    response_model=SqlAnswerOut,
    summary="Answer a question with a generated, validated, read-only SQL query",
    dependencies=[rate_limit("chat")],  # type: ignore[list-item]
)
async def ask(body: AskIn, request: Request, user_id: UserIdDep) -> SqlAnswerOut:
    service = _service(request)
    ctx = CallContext(
        user_id=user_id, request_id=request.headers.get("x-request-id"), budget=RequestBudget()
    )
    try:
        answer = await service.answer(user_id, body.question, ctx)
    except TextToSqlError as exc:
        raise ValidationFailedError(str(exc), code="sql_failed") from exc
    r = answer.result
    return SqlAnswerOut(
        sql=answer.sql,
        explanation=answer.explanation,
        columns=r.columns,
        rows=r.rows,
        row_count=r.row_count,
        truncated=r.truncated,
        elapsed_ms=r.elapsed_ms,
        attempts=[
            SqlAttemptOut(sql=a.sql, error=a.error, error_code=a.error_code)
            for a in answer.attempts
        ],
    )


@router.post(
    "/run",
    response_model=SqlAnswerOut,
    summary="Validate and run a SELECT over the analytics views (no LLM)",
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
)
async def run(body: RunIn, request: Request, user_id: UserIdDep) -> SqlAnswerOut:
    service = _service(request)
    try:
        r = await service.run_sql(user_id, body.sql)
    except (SqlValidationError, SqlExecutionError) as exc:
        raise ValidationFailedError(str(exc), code=exc.code) from exc
    return SqlAnswerOut(
        sql=r.sql,
        columns=r.columns,
        rows=r.rows,
        row_count=r.row_count,
        truncated=r.truncated,
        elapsed_ms=r.elapsed_ms,
    )
