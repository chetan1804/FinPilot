from __future__ import annotations

import uuid
from datetime import date
from typing import Any, cast

import pytest
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError

from app.core.errors import NotFoundError
from app.db.session import Database
from app.tools import default_registry
from app.tools.base import ActionPreview, Tool, ToolContext, ToolError, ToolRegistry
from app.tools.periods import PeriodSpec, parse_month, resolve_period

TODAY = date(2026, 12, 10)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("this_month", (date(2026, 12, 1), TODAY)),
        ("last_month", (date(2026, 11, 1), date(2026, 11, 30))),
        ("last_3_months", (date(2026, 9, 1), date(2026, 11, 30))),
        ("last_12_months", (date(2025, 12, 1), date(2026, 11, 30))),
        ("this_year", (date(2026, 1, 1), TODAY)),
        ("last_year", (date(2025, 1, 1), date(2025, 12, 31))),
        ("Last Month", (date(2026, 11, 1), date(2026, 11, 30))),
        ("2026-10", (date(2026, 10, 1), date(2026, 10, 31))),
        ("2026-12", (date(2026, 12, 1), TODAY)),
        ("2025", (date(2025, 1, 1), date(2025, 12, 31))),
        ("2026", (date(2026, 1, 1), TODAY)),
        ("2026-03-01..2026-03-31", (date(2026, 3, 1), date(2026, 3, 31))),
        ("2026-03-01 to 2026-03-31", (date(2026, 3, 1), date(2026, 3, 31))),
    ],
)
def test_period_specs(spec: str, expected: tuple[date, date]) -> None:
    assert resolve_period(spec, TODAY) == expected


def test_period_validation_and_legacy_object_form() -> None:
    from pydantic import BaseModel, ValidationError

    class Args(BaseModel):
        period: PeriodSpec = "this_month"

    assert Args(period={"preset": "custom", "start": "2026-03-01", "end": "2026-03-31"}).period == (
        "2026-03-01..2026-03-31"
    )
    assert Args(period={"preset": "last_month"}).period == "last_month"
    with pytest.raises(ValidationError, match="unrecognised period"):
        Args(period="sometime")
    with pytest.raises(ValidationError, match="on or before"):
        Args(period="2026-03-02..2026-03-01")


def test_schema_echo_is_unwrapped_and_specs_are_flat() -> None:
    from app.tools.base import unwrap_values

    assert unwrap_values(
        {"period": {"type": "string", "value": "2026-10"}, "n": [{"value": 1}]}
    ) == {"period": "2026-10", "n": [1]}
    spec = default_registry().get("compare_periods").spec()
    text = str(spec)
    assert "$ref" not in text and "$defs" not in text and "'title'" not in text
    assert spec["function"]["parameters"]["properties"]["period_a"]["type"] == "string"


def test_parse_month() -> None:
    assert parse_month("2026-10", TODAY) == date(2026, 10, 1)
    assert parse_month(None, TODAY) == date(2026, 12, 1)
    with pytest.raises(ValueError, match="YYYY-MM"):
        parse_month("October", TODAY)


class EchoArgs(BaseModel):
    n: int = Field(ge=0)


class EchoOut(BaseModel):
    n: int


def _ctx() -> ToolContext:
    return ToolContext(user_id=uuid.uuid4(), db=cast(Database, None))


def _registry(handler: Any, **kw: Any) -> ToolRegistry:
    return ToolRegistry([Tool("echo", "Echo n.", EchoArgs, handler, **kw)])


async def test_invoke_success_and_json_args() -> None:
    async def echo(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        return EchoOut(n=args.n)

    reg = _registry(echo)
    result = await reg.invoke("echo", '{"n": 3}', _ctx())
    assert result.ok and result.data == {"n": 3} and result.attempts == 1
    assert result.content() == '{"n": 3}'


async def test_invalid_arguments_are_reported_not_raised() -> None:
    async def echo(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        raise AssertionError("must not run")

    reg = _registry(echo)
    bad = await reg.invoke("echo", {"n": -1}, _ctx())
    assert not bad.ok and bad.error is not None
    assert bad.error["error"] == "invalid_arguments" and "n:" in bad.error["message"]
    junk = await reg.invoke("echo", "{not json", _ctx())
    assert junk.error is not None and junk.error["error"] == "invalid_arguments"
    unknown = await reg.invoke("nope", {}, _ctx())
    assert unknown.error is not None and unknown.error["error"] == "unknown_tool"
    assert "echo" in unknown.error["hint"]


async def test_transient_errors_retry_once() -> None:
    calls = {"n": 0}

    async def flaky(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("select 1", {}, Exception("connection reset"))
        return EchoOut(n=args.n)

    result = await _registry(flaky).invoke("echo", {"n": 1}, _ctx())
    assert result.ok and result.attempts == 2


async def test_persistent_transient_errors_give_up_after_one_retry() -> None:
    calls = {"n": 0}

    async def down(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        calls["n"] += 1
        raise OperationalError("select 1", {}, Exception("down"))

    result = await _registry(down).invoke("echo", {"n": 1}, _ctx())
    assert not result.ok and calls["n"] == 2
    assert result.error == {
        "error": "unavailable",
        "message": "a backing service is temporarily unavailable",
    }


async def test_domain_errors_are_not_retried() -> None:
    calls = {"n": 0}

    async def missing(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        calls["n"] += 1
        raise NotFoundError("unknown category 'Food'")

    result = await _registry(missing).invoke("echo", {"n": 1}, _ctx())
    assert calls["n"] == 1
    assert result.error == {"error": "not_found", "message": "unknown category 'Food'"}


async def test_unexpected_errors_do_not_leak_details() -> None:
    async def boom(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        raise RuntimeError("password=hunter2")

    result = await _registry(boom).invoke("echo", {"n": 1}, _ctx())
    assert result.error is not None and "hunter2" not in result.content()
    assert result.error["error"] == "internal_error"


def test_write_tools_require_preview() -> None:
    async def echo(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        return EchoOut(n=args.n)

    with pytest.raises(ValueError, match="needs a preview"):
        _registry(echo, requires_approval=True)

    async def preview(ctx: ToolContext, args: EchoArgs) -> ActionPreview:
        return ActionPreview(tool="echo", summary="s", details={}, arguments={})

    assert _registry(echo, requires_approval=True, preview=preview).get("echo").requires_approval


async def test_preview_of_read_tool_is_an_error() -> None:
    async def echo(ctx: ToolContext, args: EchoArgs) -> EchoOut:
        return EchoOut(n=args.n)

    with pytest.raises(ToolError) as exc:
        await _registry(echo).preview("echo", {"n": 1}, _ctx())
    assert exc.value.code == "not_a_write_tool"


def test_default_registry_specs_are_valid_function_schemas() -> None:
    reg = default_registry()
    expected = {
        "get_spending_summary",
        "compare_periods",
        "explain_month",
        "list_transactions",
        "find_subscriptions",
        "detect_anomalies",
        "forecast_month_end",
        "budget_status",
        "list_categories",
        "run_safe_sql",
        "create_budget",
        "recategorize",
        "add_transaction",
        "set_goal",
        "search_knowledge",
        "list_documents",
        "read_receipt",
        "simulate_prepay_vs_invest",
        "project_sip",
        "monthly_cash_flow",
        "portfolio_summary",
        "list_holdings",
        "holding_details",
        "list_sips",
        "capital_gains",
        "tax_harvest",
        "tax_saver_status",
        "compare_regimes",
        "set_tax_salary",
        "add_tax_deduction",
        "net_worth_status",
        "add_net_worth_item",
        "portfolio_health",
        "goal_plan_status",
        "required_sip",
        "retirement_status",
        "upcoming_payments",
        "insurance_check",
        "emergency_fund",
        "family_overview",
    }
    assert set(reg.names()) == expected
    writes = {n for n in reg.names() if reg.get(n).requires_approval}
    assert writes == {
        "create_budget",
        "recategorize",
        "add_transaction",
        "set_goal",
        "set_tax_salary",
        "add_tax_deduction",
        "add_net_worth_item",
    }
    for spec in reg.specs():
        fn = spec["function"]
        assert spec["type"] == "function" and fn["description"]
        assert fn["parameters"]["type"] == "object"
    assert set(reg.names("budget")) >= {"budget_status", "create_budget", "forecast_month_end"}
