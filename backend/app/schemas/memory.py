"""Long-term memory API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

MemoryKind = Literal["preference", "merchant", "goal", "correction", "fact"]


class MemoryCandidate(BaseModel):
    kind: MemoryKind
    content: str = Field(min_length=3, max_length=300)


class MemoryExtraction(BaseModel):
    memories: list[MemoryCandidate] = Field(default_factory=list, max_length=10)


class MemoryCreate(BaseModel):
    kind: MemoryKind = "fact"
    content: str = Field(min_length=3, max_length=300)


class MemoryOut(BaseModel):
    id: uuid.UUID
    kind: str
    content: str
    source_thread: str | None
    created_at: datetime
