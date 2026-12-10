"""Plain data the ML modules operate on (decoupled from the ORM)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

NON_SPEND_KINDS = frozenset({"income", "transfer"})


@dataclass(frozen=True)
class Txn:
    id: uuid.UUID
    posted_at: date
    amount: Decimal  # signed; negative = debit
    merchant: str
    description: str
    category: str | None = None
    category_kind: str = "expense"

    @property
    def is_spend(self) -> bool:
        return self.amount < 0 and self.category_kind not in NON_SPEND_KINDS

    @property
    def spend(self) -> Decimal:
        return -self.amount if self.amount < 0 else Decimal(0)
