"""Money helpers. Amounts are always `Decimal`; floats never touch money."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, Field, WithJsonSchema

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


_UNITS = {
    "k": 1_000,
    "thousand": 1_000,
    "l": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "cr": 10_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
}
_SPOKEN = re.compile(r"^(?P<num>-?\d+(?:\.\d+)?)\s*(?P<unit>[a-z]+)?$")


def parse_inr(value: Any) -> Any:
    """Read an amount the way Indians write it: ``2 lakh``, ``1.5 cr``, ``50k``, ``₹2,00,000``.

    Small models convert lakh and crore unreliably (``30 lakh`` -> 30000000), so tools accept the
    user's own words and convert here. Anything else passes through for normal validation.
    """
    if not isinstance(value, str):
        return value
    text = value.strip().lower().replace("₹", "").replace("rs.", "").replace("inr", "")
    text = text.replace(",", "").replace("_", "").strip()
    m = _SPOKEN.match(text)
    if not m:
        return value
    unit = m["unit"]
    if unit is not None and unit not in _UNITS:
        return value
    try:
        return Decimal(m["num"]) * _UNITS.get(unit or "", 1)
    except InvalidOperation:  # pragma: no cover - the regex only admits valid numbers
        return value


# A rupee amount a tool accepts as a number or in words ("30 lakh"); validated as Decimal.
InrAmount = Annotated[
    Decimal,
    BeforeValidator(parse_inr),
    WithJsonSchema(
        {
            "anyOf": [{"type": "number"}, {"type": "string"}],
            "description": "Rupees. A number, or the user's own words such as '30 lakh', "
            "'1.5 crore' or '50k' (converted exactly; do not convert them yourself).",
        }
    ),
]
