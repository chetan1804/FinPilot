"""Schema context for Text-to-SQL ("schema RAG").

The schema text is read from the database itself (view and column COMMENTs written by migration
0002), so the prompt can never drift from the real views. Worked example queries live in
``examples.yaml``; the ones most similar to the question are retrieved by embedding similarity,
with a keyword-overlap fallback when embeddings are unavailable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.sql.validator import ALLOWED_SCHEMA, ALLOWED_VIEWS

EXAMPLES_PATH = Path(__file__).with_name("examples.yaml")

_SCHEMA_SQL = text(
    """
    SELECT c.relname AS view, obj_description(c.oid, 'pg_class') AS view_comment,
           a.attname AS column, format_type(a.atttypid, a.atttypmod) AS type,
           col_description(c.oid, a.attnum) AS column_comment
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
     WHERE n.nspname = :schema AND c.relkind = 'v'
     ORDER BY c.relname, a.attnum
    """
)


@dataclass
class Column:
    name: str
    type: str
    comment: str


@dataclass
class View:
    name: str
    comment: str
    columns: list[Column] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"{ALLOWED_SCHEMA}.{self.name} -- {self.comment}"]
        lines += [f"  {c.name} {c.type}: {c.comment}" for c in self.columns]
        return "\n".join(lines)


@dataclass(frozen=True)
class SqlExample:
    question: str
    sql: str


def load_examples(path: Path = EXAMPLES_PATH) -> list[SqlExample]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [SqlExample(question=e["question"].strip(), sql=e["sql"].strip()) for e in raw]


_WORD = re.compile(r"[a-z]+")


def _tokens(text_: str) -> set[str]:
    return {w for w in _WORD.findall(text_.lower()) if len(w) > 2}


class SchemaCatalog:
    def __init__(self, views: list[View], examples: list[SqlExample]) -> None:
        self.views = views
        self.examples = examples
        self._example_vectors: np.ndarray | None = None

    @classmethod
    async def load(
        cls, engine: AsyncEngine, examples: list[SqlExample] | None = None
    ) -> SchemaCatalog:
        async with engine.connect() as conn:
            rows = (await conn.execute(_SCHEMA_SQL, {"schema": ALLOWED_SCHEMA})).mappings().all()
        views: dict[str, View] = {}
        for row in rows:
            if row["view"] not in ALLOWED_VIEWS:
                continue
            view = views.setdefault(row["view"], View(row["view"], row["view_comment"] or ""))
            view.columns.append(Column(row["column"], row["type"], row["column_comment"] or ""))
        if set(views) != ALLOWED_VIEWS:
            missing = ", ".join(sorted(ALLOWED_VIEWS - set(views)))
            raise RuntimeError(f"analytics views missing from database: {missing}")
        return cls(sorted(views.values(), key=lambda v: v.name), examples or load_examples())

    def schema_text(self) -> str:
        return "\n\n".join(v.render() for v in self.views)

    async def relevant_examples(
        self, question: str, gateway: LLMGateway | None, k: int = 4
    ) -> list[SqlExample]:
        if not self.examples:
            return []
        if gateway is not None:
            try:
                return await self._by_embedding(question, gateway, k)
            except LLMUnavailableError:
                pass
        words = _tokens(question)
        scored = sorted(self.examples, key=lambda e: -len(words & _tokens(e.question)))
        return scored[:k]

    async def _by_embedding(self, question: str, gateway: LLMGateway, k: int) -> list[SqlExample]:
        if self._example_vectors is None:
            vectors = await gateway.embed([f"search_document: {e.question}" for e in self.examples])
            self._example_vectors = _normalise(np.asarray(vectors, dtype=np.float32))
        (query,) = await gateway.embed([f"search_query: {question}"])
        q = _normalise(np.asarray([query], dtype=np.float32))[0]
        order = np.argsort(-(self._example_vectors @ q))[:k]
        return [self.examples[int(i)] for i in order]


def _normalise(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    out: np.ndarray = m / norms
    return out
