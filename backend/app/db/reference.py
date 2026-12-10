"""Deterministic ids of the system categories created by migration 0003."""

from __future__ import annotations

import uuid

NS = uuid.UUID("6f1c3c1e-5f0b-4f9e-9a4e-0d3f1a2b3c4d")


def system_category_id(name: str) -> uuid.UUID:
    return uuid.uuid5(NS, f"category:{name}")


#: System category -> kind (mirrors migration 0003; migrations stay frozen, this may grow).
CATEGORY_KINDS: dict[str, str] = {
    "Food & Dining": "expense",
    "Groceries": "expense",
    "Transport": "expense",
    "Fuel": "expense",
    "Shopping": "expense",
    "Utilities": "expense",
    "Rent": "expense",
    "Subscriptions": "expense",
    "Entertainment": "expense",
    "Health": "expense",
    "Education": "expense",
    "Travel": "expense",
    "Insurance": "expense",
    "Personal Care": "expense",
    "EMI & Loans": "expense",
    "Fees & Charges": "expense",
    "Gifts & Donations": "expense",
    "Taxes": "expense",
    "Cash Withdrawal": "expense",
    "Salary": "income",
    "Interest": "income",
    "Refunds": "income",
    "Other Income": "income",
    "Transfers": "transfer",
    "Credit Card Payment": "transfer",
    "Investments": "transfer",
}
