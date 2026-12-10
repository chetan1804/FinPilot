"""Chunking. Two strategies:

* ``structural_chunks``: markdown-aware. Splits on headings, then packs paragraphs up to a size
  limit. Each chunk is prefixed with its heading path, so it stays understandable on its own.
* ``SemanticChunker``: within each section, embeds sentences and starts a new chunk where the
  similarity between neighbouring sentences drops sharply (percentile breakpoint), then
  enforces min/max sizes. This is used when an embedder is available; otherwise it falls back
  to the structural strategy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9₹\"'(])")
_FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass
class Section:
    path: list[str]
    body: str


@dataclass
class TextChunk:
    ordinal: int
    content: str
    heading: str = ""
    meta: dict[str, str] = field(default_factory=dict)

    @property
    def token_count(self) -> int:
        return max(1, int(len(self.content.split()) * 1.3))


def strip_front_matter(text: str) -> str:
    return _FRONT_MATTER.sub("", text, count=1)


def split_sections(text: str) -> list[Section]:
    sections: list[Section] = []
    path: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(Section(list(path), body))
        buf.clear()

    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = [*path[: level - 1], m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    return sections


def _paragraphs(body: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]


def _pack(units: list[str], max_chars: int, sep: str) -> list[str]:
    chunks: list[str] = []
    current = ""
    for unit in units:
        while len(unit) > max_chars:  # a single oversized unit: hard split on sentence/space
            cut = unit.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            if current:
                chunks.append(current)
                current = ""
            chunks.append(unit[:cut].strip())
            unit = unit[cut:].strip()
        candidate = f"{current}{sep}{unit}" if current else unit
        if len(candidate) > max_chars and current:
            chunks.append(current)
            current = unit
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _with_heading(path: list[str], body: str) -> tuple[str, str]:
    heading = " > ".join(path)
    return heading, (f"{heading}\n{body}" if heading else body)


def structural_chunks(text: str, max_chars: int = 1200) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for section in split_sections(strip_front_matter(text)):
        for body in _pack(_paragraphs(section.body), max_chars, "\n\n"):
            heading, content = _with_heading(section.path, body)
            chunks.append(TextChunk(len(chunks), content, heading))
    return chunks


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for para in _paragraphs(text):
        if para.lstrip().startswith(("-", "*", "1.", "|")):
            out.extend(line.strip() for line in para.splitlines() if line.strip())
        else:
            out.extend(s.strip() for s in _SENTENCE.split(para.replace("\n", " ")) if s.strip())
    return out


class SemanticChunker:
    def __init__(
        self,
        embedder: Embedder | None,
        *,
        breakpoint_percentile: float = 85.0,
        min_chars: int = 250,
        max_chars: int = 1200,
    ) -> None:
        self.embedder = embedder
        self.breakpoint_percentile = breakpoint_percentile
        self.min_chars = min_chars
        self.max_chars = max_chars

    async def chunk(self, text: str) -> list[TextChunk]:
        if self.embedder is None:
            return structural_chunks(text, self.max_chars)
        chunks: list[TextChunk] = []
        for section in split_sections(strip_front_matter(text)):
            sents = sentences(section.body)
            if not sents:
                continue
            groups = await self._group(sents)
            for body in groups:
                for piece in _pack([body], self.max_chars, " "):
                    heading, content = _with_heading(section.path, piece)
                    chunks.append(TextChunk(len(chunks), content, heading))
        return chunks

    async def _group(self, sents: list[str]) -> list[str]:
        if len(sents) < 3 or sum(map(len, sents)) <= self.max_chars:
            return (
                [" ".join(sents)]
                if sum(map(len, sents)) <= self.max_chars
                else _pack(sents, self.max_chars, " ")
            )
        assert self.embedder is not None
        vectors = np.asarray(await self.embedder.embed(sents), dtype=np.float32)
        vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
        distances = 1.0 - np.sum(vectors[:-1] * vectors[1:], axis=1)
        threshold = float(np.percentile(distances, self.breakpoint_percentile))
        groups: list[list[str]] = [[sents[0]]]
        for i, distance in enumerate(distances, start=1):
            size = sum(len(s) for s in groups[-1])
            if (distance > threshold and size >= self.min_chars) or size + len(
                sents[i]
            ) > self.max_chars:
                groups.append([sents[i]])
            else:
                groups[-1].append(sents[i])
        if len(groups) > 1 and sum(len(s) for s in groups[-1]) < self.min_chars // 2:
            tail = groups.pop()
            groups[-1].extend(tail)
        return [" ".join(g) for g in groups]
