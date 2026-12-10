"""Text-to-SQL against real Postgres: schema catalog, RLS-scoped read-only execution, timeouts,
and the self-correction loop (LLM faked; the live-model behaviour is measured by evals)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

import pytest
from pydantic import BaseModel

from app.core.settings import Settings
from app.db.session import Database
from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.services.text_to_sql import TextToSqlError, TextToSqlService
from app.sql.catalog import SchemaCatalog
from app.sql.executor import SqlExecutionError, execute_sql
from app.sql.validator import ValidatedSql, validate_sql

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture(scope="module")
async def catalog(db: Database) -> SchemaCatalog:
    return await SchemaCatalog.load(db.readonly_engine)


class ScriptedGateway:
    """Returns pre-written SQL drafts in order and records the prompts it was shown."""

    def __init__(self, drafts: list[str]) -> None:
        self.drafts = list(drafts)
        self.prompts: list[str] = []

    async def structured(
        self, task: str, messages: Sequence[dict[str, Any]], schema: type[BaseModel], **_: Any
    ) -> BaseModel:
        self.prompts.append(str(messages[-1]["content"]))
        return schema.model_validate({"sql": self.drafts.pop(0), "explanation": "scripted"})

    async def embed(self, texts: Sequence[str], **_: Any) -> list[list[float]]:
        raise LLMUnavailableError("no embeddings in this test")


async def test_catalog_reads_comments_from_database(catalog: SchemaCatalog) -> None:
    schema = catalog.schema_text()
    assert "analytics.v_transactions -- One row per transaction" in schema
    assert "abs_amount numeric" in schema
    assert "Exclude 'transfer' from spend" in schema
    assert {v.name for v in catalog.views} == {
        "v_transactions",
        "v_monthly_category_spend",
        "v_budgets",
        "v_goals",
    }


async def test_keyword_example_retrieval(catalog: SchemaCatalog) -> None:
    examples = await catalog.relevant_examples("progress on my savings goals", None, k=2)
    assert "v_goals" in examples[0].sql


async def test_execution_is_scoped_to_user(db: Database, seeded: dict[str, uuid.UUID]) -> None:
    sql = validate_sql("SELECT count(*) AS n, count(DISTINCT account) AS a FROM v_transactions")
    asha = await execute_sql(db.readonly_engine, seeded["asha"], sql)
    rohan = await execute_sql(db.readonly_engine, seeded["rohan"], sql)
    nobody = await execute_sql(db.readonly_engine, uuid.uuid4(), sql)
    assert asha.columns == ["n", "a"]
    assert asha.rows[0][0] > 0 and rohan.rows[0][0] > 0
    assert asha.rows[0][0] != rohan.rows[0][0]
    assert nobody.rows[0][0] == 0


async def test_results_are_json_safe_and_limited(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    sql = validate_sql(
        "SELECT transaction_id, posted_at, abs_amount FROM v_transactions", max_rows=7
    )
    result = await execute_sql(db.readonly_engine, seeded["asha"], sql)
    assert result.row_count == 7 and result.truncated
    txn_id, posted_at, amount = result.rows[0]
    assert isinstance(txn_id, str) and isinstance(posted_at, str) and isinstance(amount, str)
    assert set(result.as_records()[0]) == {"transaction_id", "posted_at", "abs_amount"}


async def test_statement_timeout(db: Database, seeded: dict[str, uuid.UUID]) -> None:
    sql = validate_sql("SELECT count(*) FROM v_transactions a, v_transactions b, v_transactions c")
    with pytest.raises(SqlExecutionError) as exc:
        await execute_sql(db.readonly_engine, seeded["asha"], sql, timeout_ms=200)
    assert exc.value.code == "timeout"


async def test_readonly_role_blocks_writes_even_if_validator_is_bypassed(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    for statement in (
        "DELETE FROM public.transactions",
        "UPDATE public.transactions SET amount = 0",
        "SELECT * FROM public.users",
        "SELECT * FROM public.refresh_tokens",
        "CREATE TABLE analytics.x (id int)",
    ):
        smuggled = ValidatedSql(sql=statement)
        with pytest.raises(SqlExecutionError):
            await execute_sql(db.readonly_engine, seeded["asha"], smuggled)


async def test_self_correction_retries_with_error_feedback(
    db: Database, catalog: SchemaCatalog, seeded: dict[str, uuid.UUID]
) -> None:
    gateway = ScriptedGateway(
        [
            "SELECT * FROM users",  # rejected by the validator
            "SELECT sum(abs_amount) AS total FROM v_transactions WHERE direction = 'debitt' "
            "AND no_such_column = 1",  # fails in Postgres
            "SELECT sum(abs_amount) AS total FROM v_transactions WHERE direction = 'debit'",
        ]
    )
    service = TextToSqlService(cast(LLMGateway, gateway), db.readonly_engine, catalog)
    answer = await service.answer(seeded["asha"], "How much have I spent in total?")
    assert [a.error_code for a in answer.attempts] == ["forbidden_table", "execution_error", None]
    assert "Your previous attempt failed" not in gateway.prompts[0]
    assert "forbidden_table" not in gateway.prompts[1] and "is not allowed" in gateway.prompts[1]
    assert "no_such_column" in gateway.prompts[2]
    assert float(answer.result.rows[0][0]) > 0
    assert answer.sql.startswith("SELECT SUM(abs_amount)")


async def test_gives_up_after_max_retries(
    db: Database, catalog: SchemaCatalog, seeded: dict[str, uuid.UUID]
) -> None:
    gateway = ScriptedGateway(["DROP TABLE x"] * 3)
    service = TextToSqlService(cast(LLMGateway, gateway), db.readonly_engine, catalog)
    with pytest.raises(TextToSqlError) as exc:
        await service.answer(seeded["asha"], "drop everything")
    assert len(exc.value.attempts) == 3
