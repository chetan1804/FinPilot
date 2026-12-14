"""Production safety (ADR-0027): sign-up policy, startup checks, hidden docs, demo password."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.settings import DEFAULT_JWT_SECRET, Settings
from app.main import UnsafeProductionSettingsError, create_app
from app.scripts.seed import demo_password
from app.scripts.synthetic import DEMO_PASSWORD

GOOD: dict[str, Any] = {
    "env": "prod",
    "jwt_secret": "x" * 48,
    "registration": "allowlist",
    "registration_allowlist": ["tester@example.com"],
    "metrics_token": "m" * 32,
}


def S(**kw: Any) -> Settings:  # noqa: N802 - reads like the class
    """Settings from plain values (strings for secrets), as the environment gives them."""
    return Settings.model_validate(kw)


def test_may_register() -> None:
    assert S(registration="open").may_register("anyone@x.com")
    assert not S(registration="closed").may_register("tester@example.com")
    s = S(registration="allowlist",
                 registration_allowlist=[" Tester@Example.com ", "@team.dev", ""])  # fmt: skip
    assert s.may_register("tester@example.com") and s.may_register("TESTER@example.com")
    assert s.may_register("new.person@team.dev")
    assert not s.may_register("other@example.com") and not s.may_register("x@evilteam.dev")


def test_production_problems() -> None:
    assert S(**GOOD).production_problems() == []
    bad = S(env="prod", jwt_secret=DEFAULT_JWT_SECRET)
    problems = " ".join(bad.production_problems())
    assert "JWT_SECRET" in problems and "REGISTRATION" in problems and "METRICS_TOKEN" in problems
    assert "JWT_SECRET" in " ".join(S(**GOOD | {"jwt_secret": "short"}).production_problems())


def test_open_signup_needs_a_daily_ai_cap() -> None:
    uncapped = S(**GOOD | {"registration": "open"})
    assert "AI_DAILY_BUDGET_USD" in " ".join(uncapped.production_problems())
    capped = S(**GOOD | {"registration": "open", "ai_daily_budget_usd": "0.50"})
    assert capped.production_problems() == []
    assert str(capped.ai_daily_budget_usd) == "0.50"


def test_prod_app_refuses_unsafe_settings_and_hides_docs() -> None:
    with pytest.raises(UnsafeProductionSettingsError, match="REGISTRATION is open"):
        create_app(S(**GOOD | {"registration": "open"}))
    create_app(S(**GOOD | {"registration": "open", "ai_daily_budget_usd": "0.50"}))
    app = create_app(S(**GOOD))
    assert app.docs_url is None and app.redoc_url is None and app.openapi_url is None
    local = create_app(S(env="local"))  # local defaults still start, with docs
    assert local.docs_url == "/docs" and local.openapi_url == "/openapi.json"


def test_demo_password() -> None:
    assert demo_password(S(env="local")) == DEMO_PASSWORD
    assert demo_password(S(env="local", seed_demo_password="mine-123456")) == "mine-123456"
    assert demo_password(S(env="prod", seed_demo_password="a-private-pass")) == "a-private-pass"
    for bad in (None, DEMO_PASSWORD, "short"):
        with pytest.raises(SystemExit, match="SEED_DEMO_PASSWORD"):
            demo_password(S(env="prod", seed_demo_password=bad))
