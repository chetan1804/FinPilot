from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.core.text import normalize_merchant
from app.db.reference import CATEGORY_KINDS
from app.ml.types import Txn
from app.scripts.synthetic import PERSONAS, generate

END = date(2026, 11, 30)


def to_txns(persona_index: int = 0) -> list[Txn]:
    out = []
    for i, s in enumerate(generate(PERSONAS[persona_index], END)):
        out.append(
            Txn(
                id=uuid.uuid5(uuid.NAMESPACE_OID, f"{persona_index}:{i}"),
                posted_at=s.posted_at,
                amount=s.amount,
                merchant=normalize_merchant(s.description),
                description=s.description,
                category=s.category,
                category_kind=CATEGORY_KINDS.get(s.category or "", "expense"),
            )
        )
    return out


@pytest.fixture(scope="session")
def asha() -> list[Txn]:
    return to_txns(0)


@pytest.fixture(scope="session")
def rohan() -> list[Txn]:
    return to_txns(1)
