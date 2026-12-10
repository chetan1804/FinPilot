"""Money helpers. Amounts are always `Decimal`; floats never touch money."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import Field

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
TWO_PLACES = Decimal("0.01")


def q(value: Decimal | int | str) -> Decimal:
    """Quantize to 2 decimal places with banker-safe half-up rounding."""
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def format_inr(amount: Decimal) -> str:
    """Format using the Indian numbering system: ₹1,23,456.70."""
    sign = "-" if amount < 0 else ""
    whole, frac = f"{abs(q(amount)):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}₹{whole}.{frac}"
