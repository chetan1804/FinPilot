from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal

from app.scripts.synthetic import PERSONAS, generate

END = date(2026, 11, 30)


def test_deterministic() -> None:
    assert generate(PERSONAS[0], END) == generate(PERSONAS[0], END)


def test_twelve_months_of_salary() -> None:
    txns = generate(PERSONAS[0], END)
    salaries = [t for t in txns if t.category == "Salary"]
    assert len(salaries) == 12
    assert min(t.posted_at for t in txns) >= date(2025, 12, 1)
    assert max(t.posted_at for t in txns) <= END


def test_planted_netflix_price_hike() -> None:
    netflix = sorted(
        (t for t in generate(PERSONAS[0], END) if "NETFLIX" in t.description),
        key=lambda t: t.posted_at,
    )
    amounts = [-t.amount for t in netflix]
    assert amounts[0] == Decimal(649) and amounts[-1] == Decimal(799)


def test_planted_duplicate_charge() -> None:
    txns = generate(PERSONAS[0], END)
    keys = Counter((t.posted_at, t.amount) for t in txns if "SWIGGY/77123456000" in t.description)
    assert max(keys.values()) == 2


def test_october_is_expensive() -> None:
    txns = generate(PERSONAS[0], END)

    def spend(month: int) -> Decimal:
        return -sum(
            (
                t.amount
                for t in txns
                if t.posted_at.month == month
                and t.amount < 0
                and t.category not in ("Credit Card Payment", "Investments", "Transfers")
            ),
            Decimal(0),
        )

    others = [spend(m) for m in (7, 8, 9, 11)]
    assert spend(10) > max(others) * Decimal("1.3")
