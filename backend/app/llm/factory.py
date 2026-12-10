"""Build the process-wide LLM gateway from settings."""

from __future__ import annotations

from app.core.settings import Settings
from app.db.session import Database
from app.llm.config import load_models_config
from app.llm.gateway import LLMGateway, Redactor
from app.llm.usage import DbUsageSink


def build_gateway(
    settings: Settings, db: Database | None, redactor: Redactor | None = None
) -> LLMGateway:
    config = load_models_config(
        settings.models_config_path, settings.model_profile, settings.ollama_base_url
    )
    return LLMGateway(config, sink=DbUsageSink(db) if db else None, redactor=redactor)
