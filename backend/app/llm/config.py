"""Load `config/models.yaml`: task -> ordered fallback chain of model specs (ADR-0002)."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Task = Literal[
    "router", "analysis", "critic", "extraction_vision", "memory_extraction", "judge", "embeddings"
]
TASKS: tuple[str, ...] = Task.__args__  # type: ignore[attr-defined]
_ENV = re.compile(r"\$\{([A-Z0-9_]+)\}")
_ENV_DEFAULTS = {
    "OLLAMA_BASE_URL": "http://localhost:11434",
    "AWS_REGION_NAME": "us-east-1",
    "VERTEXAI_LOCATION": "us-central1",
}


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str
    api_base: str | None = None
    max_tokens: int | None = None
    timeout_s: float | None = None
    temperature: float | None = None
    # False for models that reject sampling settings (current Claude models return a 400 on
    # any non-default temperature): no temperature is sent, whatever the caller asks for.
    sampling: bool = True
    # How `structured()` asks for JSON: "schema" sends it as response_format; "prompt" relies
    # on the schema already in the system instruction plus the parse-and-repair loop.
    structured: Literal["schema", "prompt"] = "schema"

    @property
    def is_local(self) -> bool:
        return self.model.startswith(("ollama/", "ollama_chat/"))

    def extra_params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class ModelsConfig(BaseModel):
    profile: str
    timeout_s: float = 60
    retries: int = 2
    temperature: float = 0.0
    tasks: dict[str, list[ModelSpec]] = Field(default_factory=dict)

    def chain(self, task: str) -> list[ModelSpec]:
        if task not in self.tasks or not self.tasks[task]:
            raise KeyError(f"no models configured for task {task!r} in profile {self.profile!r}")
        return self.tasks[task]


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV.sub(
            lambda m: os.environ.get(m.group(1), _ENV_DEFAULTS.get(m.group(1), "")), value
        )
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def load_models_config(
    path: Path, profile: str, ollama_base_url: str | None = None
) -> ModelsConfig:
    if ollama_base_url:
        os.environ.setdefault("OLLAMA_BASE_URL", ollama_base_url)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    profiles = raw.get("profiles", {})
    if profile not in profiles:
        raise KeyError(f"unknown model profile {profile!r}; available: {', '.join(profiles)}")
    defaults = raw.get("defaults", {})
    tasks = {
        task: [ModelSpec.model_validate(_expand(s)) for s in specs]
        for task, specs in profiles[profile].items()
    }
    missing = [t for t in TASKS if t not in tasks]
    if missing:
        raise ValueError(f"profile {profile!r} is missing tasks: {', '.join(missing)}")
    return ModelsConfig(profile=profile, tasks=tasks, **defaults)


@lru_cache(maxsize=8)
def cached_models_config(path: str, profile: str, ollama_base_url: str | None) -> ModelsConfig:
    return load_models_config(Path(path), profile, ollama_base_url)
