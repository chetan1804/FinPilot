"""Static validation of LLM-generated SQL (ADR-0004). First line of defence only: the read-only
role, RLS and statement timeout are the real boundary.

Rules:
* exactly one statement, parsed as PostgreSQL;
* only SELECT / set operations / CTEs: no DML, DDL, utility, locking or SELECT INTO anywhere;
* every table is a whitelisted analytics view (or a CTE defined in the query);
* functions: typed built-ins except a denylist; unknown/anonymous functions must be allowlisted;
* the outermost query gets `LIMIT <= max_rows` (added or clamped).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

ALLOWED_VIEWS: frozenset[str] = frozenset(
    {"v_transactions", "v_monthly_category_spend", "v_budgets", "v_goals"}
)
ALLOWED_SCHEMA = "analytics"
MAX_SQL_CHARS = 6000
DEFAULT_MAX_ROWS = 500

FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,
    exp.Copy,
    exp.Grant,
    exp.Set,
    exp.Transaction,
    exp.Lock,
    exp.Into,
    exp.Pragma,
    exp.Use,
    exp.Describe,
)
# Functions sqlglot does not model as typed expressions that are still safe to call.
ALLOWED_ANONYMOUS: frozenset[str] = frozenset(
    {
        "date_part",
        "to_char",
        "to_date",
        "make_date",
        "justify_interval",
        "age",
        "initcap",
        "split_part",
        "btrim",
        "ltrim",
        "rtrim",
        "regexp_replace",
        "width_bucket",
        "percentile_disc",
        "percentile_cont",
        "mode",
        "string_agg",
        "bool_and",
        "bool_or",
        "every",
        "nullif",
        "greatest",
        "least",
        "round",
        "trunc",
        "ceil",
        "floor",
        "abs",
        "sign",
        "date_trunc",
        "extract",
        "generate_series",
        "isodow",
        "lag",
        "lead",
        "first_value",
        "last_value",
        "ntile",
        "rank",
        "dense_rank",
        "row_number",
        "cume_dist",
        "percent_rank",
    }
)
DENIED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "lo_import",
        "lo_export",
        "lo_get",
        "dblink",
        "dblink_exec",
        "set_config",
        "current_setting",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "query_to_xml",
        "table_to_xml",
        "query_to_xmlschema",
        "xpath",
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "txid_current",
        "inet_server_addr",
        "version",
        "current_version",
        "current_schema",
        "current_role",
        "current_user",
        "session_user",
        "current_database",
        "pg_backend_pid",
        "pg_get_userbyid",
        "has_table_privilege",
        "pg_notify",
        "copy",
        "read_csv",
        "read_parquet",
    }
)


class SqlValidationError(ValueError):
    def __init__(self, message: str, code: str = "invalid_sql") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ValidatedSql:
    sql: str
    views: set[str] = field(default_factory=set)
    limit: int = DEFAULT_MAX_ROWS
    limit_added: bool = False


def _func_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def _pin_clock(tree: exp.Expression, today: dt.date) -> exp.Expression:
    """Replace CURRENT_DATE / now() with literals so "today" follows the app clock
    (FINPILOT_TODAY in evals) instead of the database server's."""

    def swap(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.CurrentDate):
            return exp.cast(exp.Literal.string(today.isoformat()), exp.DataType.Type.DATE)
        if isinstance(node, (exp.CurrentTimestamp, exp.Localtimestamp)):
            return exp.cast(
                exp.Literal.string(f"{today.isoformat()} 23:59:59"), exp.DataType.Type.TIMESTAMP
            )
        return node

    return tree.transform(swap, copy=False)


def validate_sql(
    sql: str, max_rows: int = DEFAULT_MAX_ROWS, today: dt.date | None = None
) -> ValidatedSql:
    if not sql or not sql.strip():
        raise SqlValidationError("empty query", "empty")
    if len(sql) > MAX_SQL_CHARS:
        raise SqlValidationError(f"query longer than {MAX_SQL_CHARS} characters", "too_long")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as exc:
        raise SqlValidationError(
            f"could not parse SQL: {str(exc).splitlines()[0]}", "parse_error"
        ) from exc
    if len(statements) != 1:
        raise SqlValidationError("exactly one statement is allowed", "multiple_statements")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise SqlValidationError(
            f"only SELECT queries are allowed (got {type(tree).__name__})", "not_select"
        )

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise SqlValidationError(f"{type(node).__name__} is not allowed", "forbidden_statement")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise SqlValidationError("row locking clauses are not allowed", "forbidden_statement")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    views: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        schema = (table.db or "").lower()
        if table.catalog:
            raise SqlValidationError(f"cross-database reference {table.sql()!r}", "forbidden_table")
        if not name:
            raise SqlValidationError("table functions are not allowed", "forbidden_table")
        if not schema and name in cte_names:
            continue
        if schema not in ("", ALLOWED_SCHEMA) or name not in ALLOWED_VIEWS:
            allowed = ", ".join(f"{ALLOWED_SCHEMA}.{v}" for v in sorted(ALLOWED_VIEWS))
            raise SqlValidationError(
                f"table {table.sql()!r} is not allowed; use one of: {allowed}", "forbidden_table"
            )
        table.set("db", exp.to_identifier(ALLOWED_SCHEMA))
        views.add(name)
    if not views:
        raise SqlValidationError("query must read from an analytics view", "no_table")

    for func in tree.find_all(exp.Func):
        name = _func_name(func)
        if name in DENIED_FUNCTIONS:
            raise SqlValidationError(f"function {name}() is not allowed", "forbidden_function")
        if isinstance(func, exp.Anonymous) and name not in ALLOWED_ANONYMOUS:
            raise SqlValidationError(f"function {name}() is not allowed", "forbidden_function")

    if today is not None:
        _pin_clock(tree, today)  # in place; the root is a SELECT/set operation, never swapped

    limit_added = False
    if isinstance(tree, exp.Select):
        current = tree.args.get("limit")
        value = _limit_value(current)
        if value is None or value > max_rows:
            tree = tree.limit(max_rows, copy=False)
            limit_added = True
    else:
        tree = exp.select("*").from_(tree.subquery("q")).limit(max_rows)
        limit_added = True

    return ValidatedSql(
        sql=tree.sql(dialect="postgres"), views=views, limit=max_rows, limit_added=limit_added
    )


def _limit_value(limit: exp.Expression | None) -> int | None:
    if limit is None:
        return None
    expression = limit.args.get("expression")
    if isinstance(expression, exp.Literal) and not expression.is_string:
        try:
            return int(expression.this)
        except ValueError:
            return None
    return None  # non-literal limits are replaced
