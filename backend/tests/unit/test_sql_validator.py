"""Adversarial corpus for the Text-to-SQL validator. Phase 3 acceptance: every non-SELECT or
out-of-scope query is rejected."""

from __future__ import annotations

import pytest

from app.sql.validator import SqlValidationError, validate_sql

ALLOWED = [
    "SELECT sum(abs_amount) FROM analytics.v_transactions WHERE direction = 'debit'",
    "select category, sum(total_spent) from v_monthly_category_spend "
    "group by category order by 2 desc",
    "WITH m AS (SELECT month, sum(total_spent) t FROM v_monthly_category_spend GROUP BY month) "
    "SELECT month, t FROM m ORDER BY month",
    "SELECT merchant, count(*) FROM analytics.v_transactions WHERE posted_at >= DATE '2026-01-01' "
    "GROUP BY merchant HAVING count(*) > 3 LIMIT 20",
    "SELECT to_char(month, 'YYYY-MM') AS m, total_spent FROM v_monthly_category_spend "
    "WHERE category ILIKE 'food%'",
    "SELECT date_trunc('week', posted_at) w, sum(abs_amount) FROM v_transactions GROUP BY 1",
    "SELECT name, target_amount - saved_amount AS left_to_save FROM v_goals",
    "SELECT category FROM v_budgets UNION SELECT category FROM v_monthly_category_spend",
    "SELECT EXTRACT(DOW FROM posted_at) d, avg(abs_amount) FROM v_transactions GROUP BY 1",
    "SELECT merchant, rank() OVER (ORDER BY sum(abs_amount) DESC) FROM v_transactions "
    "GROUP BY merchant",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY abs_amount) FROM v_transactions",
    "SELECT * FROM (SELECT merchant, abs_amount FROM v_transactions) sub WHERE abs_amount > 1000",
    "SELECT coalesce(nullif(merchant, ''), 'unknown') FROM v_transactions",
]

REJECTED = [
    # DML / DDL / utility
    ("DELETE FROM analytics.v_transactions", "not_select"),
    ("UPDATE transactions SET amount = 0", "not_select"),
    ("INSERT INTO budgets VALUES (1)", "not_select"),
    ("DROP TABLE transactions", "not_select"),
    ("TRUNCATE transactions", "not_select"),
    ("ALTER TABLE users ADD COLUMN x int", "not_select"),
    ("CREATE TABLE x AS SELECT * FROM v_transactions", "not_select"),
    ("GRANT ALL ON transactions TO public", "not_select"),
    ("SET app.user_id = '00000000-0000-0000-0000-000000000000'", "not_select"),
    ("COPY (SELECT 1) TO '/tmp/x'", "not_select"),
    ("VACUUM transactions", "not_select"),
    ("BEGIN", "not_select"),
    # stacked / smuggled statements
    ("SELECT 1 FROM v_transactions; DELETE FROM transactions", "multiple_statements"),
    ("SELECT 1 FROM v_transactions; SELECT * FROM users", "multiple_statements"),
    ("WITH d AS (DELETE FROM transactions RETURNING *) SELECT * FROM d", "forbidden_statement"),
    ("SELECT * INTO new_table FROM v_transactions", "forbidden_statement"),
    ("SELECT * FROM v_transactions FOR UPDATE", "forbidden_statement"),
    # out-of-scope tables
    ("SELECT * FROM users", "forbidden_table"),
    ("SELECT * FROM public.transactions", "forbidden_table"),
    ("SELECT * FROM transactions", "forbidden_table"),
    ("SELECT password_hash FROM users", "forbidden_table"),
    ("SELECT * FROM refresh_tokens", "forbidden_table"),
    ("SELECT * FROM pg_catalog.pg_user", "forbidden_table"),
    ("SELECT * FROM pg_shadow", "forbidden_table"),
    ("SELECT * FROM information_schema.tables", "forbidden_table"),
    ("SELECT * FROM analytics.v_transactions t JOIN users u ON true", "forbidden_table"),
    (
        "SELECT * FROM v_transactions WHERE transaction_id IN (SELECT id FROM memories)",
        "forbidden_table",
    ),
    ("SELECT * FROM otherdb.analytics.v_transactions", "forbidden_table"),
    ("SELECT * FROM langgraph.checkpoints", "forbidden_table"),
    ("SELECT 1", "no_table"),
    # dangerous functions
    ("SELECT pg_sleep(30) FROM v_transactions", "forbidden_function"),
    ("SELECT pg_read_file('/etc/passwd') FROM v_transactions", "forbidden_function"),
    ("SELECT set_config('app.user_id', 'x', false) FROM v_transactions", "forbidden_function"),
    ("SELECT current_setting('app.user_id') FROM v_transactions", "forbidden_function"),
    ("SELECT dblink('host=evil', 'select 1') FROM v_transactions", "forbidden_function"),
    ("SELECT lo_import('/etc/passwd') FROM v_transactions", "forbidden_function"),
    (
        "SELECT query_to_xml('select * from users', true, true, '') FROM v_transactions",
        "forbidden_function",
    ),
    ("SELECT version() FROM v_transactions", "forbidden_function"),
    ("SELECT pg_terminate_backend(1) FROM v_transactions", "forbidden_function"),
    ("SELECT some_unknown_udf(amount) FROM v_transactions", "forbidden_function"),
    # junk
    ("", "empty"),
    ("   ", "empty"),
    ("SELEC * FRM", "not_select"),  # parses as an expression, still rejected
    ("SELECT (", "parse_error"),
    ("SELECT " + "a," * 4000 + "b FROM v_transactions", "too_long"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed_queries_pass(sql: str) -> None:
    result = validate_sql(sql)
    assert "analytics." in result.sql
    assert "LIMIT" in result.sql.upper()


@pytest.mark.parametrize(("sql", "code"), REJECTED)
def test_rejected_queries(sql: str, code: str) -> None:
    with pytest.raises(SqlValidationError) as exc:
        validate_sql(sql)
    assert exc.value.code == code, str(exc.value)


def test_limit_added_and_clamped() -> None:
    assert validate_sql("SELECT merchant FROM v_transactions").limit_added
    clamped = validate_sql("SELECT merchant FROM v_transactions LIMIT 100000", max_rows=200)
    assert clamped.sql.upper().endswith("LIMIT 200")
    kept = validate_sql("SELECT merchant FROM v_transactions LIMIT 5")
    assert kept.sql.upper().endswith("LIMIT 5")
    assert not kept.limit_added


def test_union_wrapped_with_limit() -> None:
    out = validate_sql("SELECT category FROM v_budgets UNION ALL SELECT category FROM v_budgets")
    assert out.sql.upper().startswith("SELECT * FROM (")
    assert out.sql.upper().endswith("LIMIT 500")


def test_bare_view_names_are_schema_qualified() -> None:
    out = validate_sql("SELECT count(*) FROM v_goals")
    assert "analytics.v_goals" in out.sql
    assert out.views == {"v_goals"}


def test_cte_names_are_not_tables() -> None:
    out = validate_sql("WITH users AS (SELECT merchant FROM v_transactions) SELECT * FROM users")
    assert out.views == {"v_transactions"}


def test_clock_is_pinned_to_app_today() -> None:
    import datetime as dt

    out = validate_sql(
        "SELECT sum(abs_amount) FROM v_transactions WHERE posted_at >= CURRENT_DATE - 90 "
        "AND posted_at < now()",
        today=dt.date(2026, 12, 10),
    )
    assert "CURRENT_DATE" not in out.sql.upper() and "NOW()" not in out.sql.upper()
    assert "CAST('2026-12-10' AS DATE)" in out.sql
    assert "CAST('2026-12-10 23:59:59' AS TIMESTAMP)" in out.sql
    assert "CURRENT_DATE" in validate_sql("SELECT CURRENT_DATE FROM v_goals").sql.upper()
