"""Versioned Jinja2 prompt templates (ADR: prompts are files, never inline strings).

Layout: ``app/prompts/<agent>/<name>.v<N>.j2``. Each file starts with YAML front matter::

    ---
    owner: categorizer
    version: 1
    description: ...
    ---

``render_prompt("categorizer/classify")`` renders the highest version unless pinned with
``version=``. Partials live in ``app/prompts/_partials`` and are pulled in with ``{% include %}``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import jinja2
import yaml

from app.core.brand import PRODUCT_NAME

PROMPTS_DIR = Path(__file__).resolve().parent
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_VERSIONED = re.compile(r"^(?P<name>.+)\.v(?P<version>\d+)\.j2$")

_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(PROMPTS_DIR)),
    undefined=jinja2.StrictUndefined,
    autoescape=False,  # noqa: S701 - prompts are plain text, not HTML
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)
# Templates say {{ product }}, so a rename never needs a prompt change.
_env.globals["product"] = PRODUCT_NAME


@dataclass(frozen=True)
class PromptTemplate:
    key: str  # "<agent>/<name>"
    version: int
    owner: str
    description: str
    path: Path
    body: str


def _parse(path: Path) -> PromptTemplate:
    raw = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(raw)
    if not match:
        raise ValueError(f"{path}: missing YAML front matter")
    meta = yaml.safe_load(match.group(1)) or {}
    m = _VERSIONED.match(path.name)
    if not m:
        raise ValueError(f"{path}: name must be <name>.v<N>.j2")
    key = f"{path.parent.relative_to(PROMPTS_DIR).as_posix()}/{m.group('name')}"
    version = int(m.group("version"))
    if int(meta.get("version", version)) != version:
        raise ValueError(f"{path}: front-matter version does not match file name")
    if not meta.get("owner"):
        raise ValueError(f"{path}: front matter needs an owner")
    return PromptTemplate(
        key, version, str(meta["owner"]), str(meta.get("description", "")), path, raw[match.end() :]
    )


@lru_cache(maxsize=1)
def registry() -> dict[str, dict[int, PromptTemplate]]:
    out: dict[str, dict[int, PromptTemplate]] = {}
    for path in sorted(PROMPTS_DIR.rglob("*.j2")):
        if "_partials" in path.parts:
            continue
        t = _parse(path)
        out.setdefault(t.key, {})[t.version] = t
    return out


def get_prompt(key: str, version: int | None = None) -> PromptTemplate:
    versions = registry().get(key)
    if not versions:
        raise KeyError(f"unknown prompt {key!r}")
    return versions[version if version is not None else max(versions)]


def render_prompt(key: str, version: int | None = None, **variables: Any) -> str:
    template = get_prompt(key, version)
    return _env.from_string(template.body).render(**variables).strip()
