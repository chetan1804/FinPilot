from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.money import format_inr, q
from app.core.text import normalize_merchant


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("UPI/SWIGGY/123456789012/swiggy@icici", "swiggy"),
        ("POS NETFLIX.COM 998877665544", "netflix"),
        ("ECOM AMAZON PRIME MEMBERSHIP 123456", "amazon prime membership"),
        ("NEFT CR-ACME TECHNOLOGIES PVT LTD-SALARY NOV 2026", "acme technologies salary nov"),
        ("BIL/BPAY/BESCOM ELECTRICITY/123456789", "bescom electricity"),
    ],
)
def test_normalize_merchant(raw: str, expected: str) -> None:
    assert normalize_merchant(raw) == expected


def test_normalize_merchant_never_empty() -> None:
    assert normalize_merchant("123456789") != ""


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (Decimal("123456.7"), "₹1,23,456.70"),
        (Decimal("999"), "₹999.00"),
        (Decimal("-1500.5"), "-₹1,500.50"),
        (Decimal("10000000"), "₹1,00,00,000.00"),
    ],
)
def test_format_inr(amount: Decimal, text: str) -> None:
    assert format_inr(amount) == text


def test_q_rounds_half_up() -> None:
    assert q(Decimal("1.005")) == Decimal("1.01")
