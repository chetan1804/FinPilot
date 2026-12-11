from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.money import InrAmount, parse_inr


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("30 lakh", Decimal(3_000_000)),
        ("2L", Decimal(200_000)),
        ("2 lakhs", Decimal(200_000)),
        ("1.5 crore", Decimal(15_000_000)),
        ("1.25cr", Decimal(12_500_000)),
        ("50k", Decimal(50_000)),
        ("₹2,00,000", Decimal(200_000)),
        ("Rs. 15000", Decimal(15_000)),
        ("12 lacs", Decimal(1_200_000)),
        ("4500", Decimal(4_500)),
    ],
)
def test_reads_indian_amounts(text: str, expected: Decimal) -> None:
    assert parse_inr(text) == expected


def test_non_strings_and_unknown_words_pass_through() -> None:
    assert parse_inr(250000) == 250000
    assert parse_inr("two lakh") == "two lakh"
    assert parse_inr("5 dollars") == "5 dollars"


def test_inr_amount_type_validates_after_parsing() -> None:
    adapter = TypeAdapter(InrAmount)
    assert adapter.validate_python("30 lakh") == Decimal(3_000_000)
    assert adapter.validate_python(1234.5) == Decimal("1234.5")
    with pytest.raises(ValidationError):
        adapter.validate_python("lots")
