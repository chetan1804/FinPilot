"""Application settings, loaded from environment variables (and `.env`) via pydantic-settings."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.brand import PRODUCT_NAME

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_JWT_SECRET = "change-me-in-production-please-32-bytes-min"  # noqa: S105 - local only


class Settings(BaseSettings):
    """All runtime configuration. Secrets are `SecretStr` so they never render in logs or reprs."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["local", "test", "ci", "prod"] = "local"
    app_name: str = PRODUCT_NAME
    log_level: str = "INFO"
    log_json: bool = True

    # Database. `database_url` is the app role (subject to RLS); `database_readonly_url` is the
    # Text-to-SQL role; `database_admin_url` (owner) is only used by migrations and the seeder.
    database_url: PostgresDsn = Field(
        default=PostgresDsn(
            "postgresql+asyncpg://finpilot_app:finpilot_app@localhost:5434/finpilot"
        )
    )
    database_readonly_url: PostgresDsn = Field(
        default=PostgresDsn(
            "postgresql+asyncpg://finpilot_readonly:finpilot_readonly@localhost:5434/finpilot"
        )
    )
    database_admin_url: PostgresDsn = Field(
        default=PostgresDsn("postgresql+asyncpg://finpilot:finpilot@localhost:5434/finpilot")
    )
    db_pool_size: int = 10
    db_statement_timeout_ms: int = 15_000

    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6380/0"))

    # Auth
    jwt_secret: SecretStr = SecretStr(DEFAULT_JWT_SECRET)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 14 * 24 * 3600

    # Sign-up: "open", "allowlist" (emails or "@domain" entries below) or "closed".
    # Production accepts "open" only with a daily AI cap per user (see production_problems).
    registration: Literal["open", "allowlist", "closed"] = "open"
    registration_allowlist: list[str] = []
    # Most one user's AI calls (chat, receipts) may cost per UTC day; None means no cap. With
    # open sign-up this bounds what any one account can spend of the operator's model budget.
    ai_daily_budget_usd: Decimal | None = None

    # Demo seed: production needs its own password (the default one is published in the
    # README) and doesn't make a demo user an admin.
    seed_demo_password: SecretStr | None = None

    # Rate limits (requests per window per user)
    rate_limit_window_seconds: int = 60
    rate_limit_default: int = 120
    rate_limit_chat: int = 20
    # Login and sign-up attempts per email per auth window (password guessing)
    auth_rate_window_seconds: int = 300
    rate_limit_login: int = 10
    rate_limit_register: int = 5

    cors_origins: list[str] = ["http://localhost:3000"]
    base_currency: str = "INR"

    # LLM / agents
    models_config_path: Path = REPO_ROOT / "config" / "models.yaml"
    model_profile: str = "local"
    ollama_base_url: str = "http://localhost:11434"
    semantic_cache_enabled: bool = True
    semantic_cache_threshold: float = 0.95
    sql_max_rows: int = 500
    sql_max_retries: int = 2
    agent_max_tokens: int = 60_000
    rerank_provider: str = "fastembed"  # fastembed | cohere | none
    rerank_model: str | None = None
    rag_rewrites: int = 2
    agent_max_cost_usd: Decimal = Decimal("0.25")

    # Guardrails (ADR-0008)
    guardrail_provider: Literal["local", "nemo", "bedrock"] = "local"
    guardrail_llm_mode: Literal["always", "borderline", "off"] = "always"  # LLM safety classifier
    # model task (config/models.yaml) for the classifier; "critic" = qwen2.5 7B locally (see EVALS)
    guardrail_classifier_task: str = "critic"
    pii_redaction: bool = True
    pii_spacy_model: str = "en_core_web_sm"
    bedrock_guardrail_id: str | None = None
    bedrock_guardrail_version: str = "DRAFT"
    aws_region: str = "ap-south-1"

    metrics_token: SecretStr | None = None  # set in the cloud: /metrics then needs this bearer

    # Tracing (off unless an exporter is configured)
    otel_exporter_otlp_endpoint: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # Mutual fund NAVs (ADR-0017): AMFI publishes every scheme's NAV daily in one text file.
    amfi_nav_url: str = "https://www.amfiindia.com/spages/NAVAll.txt"
    nav_refresh_enabled: bool = True
    # Default slab rate for short-term gains on non-equity funds when the user gives none (ADR-0018)
    tax_slab_rate_pct: float = Field(default=30.0, ge=0, le=45)

    # Long-term memory (ARCHITECTURE §11)
    memory_enabled: bool = True
    memory_idle_seconds: int = 120  # extraction runs this long after a turn (thread idle)
    memory_retention_days: int = 7  # soft-deleted memories are purged after this

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_production(self) -> bool:
        return self.env == "prod"

    def may_register(self, email: str) -> bool:
        if self.registration == "open":
            return True
        if self.registration == "closed":
            return False
        email = email.strip().lower()
        domain = "@" + email.rsplit("@", 1)[-1]
        allowed = {e.strip().lower() for e in self.registration_allowlist if e.strip()}
        return email in allowed or domain in allowed

    def production_problems(self) -> list[str]:
        """Settings that are fine locally but unsafe on a public domain."""
        problems = []
        secret = self.jwt_secret.get_secret_value()
        if secret == DEFAULT_JWT_SECRET or len(secret) < 32:
            problems.append("JWT_SECRET is the default or shorter than 32 characters")
        if self.registration == "open" and self.ai_daily_budget_usd is None:
            problems.append(
                "REGISTRATION is open without AI_DAILY_BUDGET_USD; set a daily AI cap per user, "
                "or use allowlist or closed"
            )
        if self.metrics_token is None:
            problems.append("METRICS_TOKEN is not set, so /metrics would be public")
        return problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
