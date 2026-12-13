"""Emergency fund check (ADR-0026): tiers, statuses and the headline."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.emergency.fund import Source, check, default_target, is_liquid_fund
from app.schemas.emergency import EmergencyOut
from app.tools.emergency_tools import headline


def test_tiers_and_months() -> None:
    sources = [Source("instant", "Bank", 100_000), Source("days", "Liquid", 50_000),
               Source("fd", "FD", 150_000), Source("instant", "Overdrawn", -5_000)]  # fmt: skip
    c = check(sources, 60_000, 6)
    assert c.by_tier == {"instant": 100_000, "days": 50_000, "fd": 150_000}
    assert c.have == 300_000 and c.months == 5 and c.status == "partial"
    assert c.target == 360_000 and c.gap == 60_000 and c.surplus == 0


@pytest.mark.parametrize(
    ("have", "status"), [(360_000, "enough"), (180_000, "partial"), (179_999, "low")]
)
def test_status(have: float, status: str) -> None:
    c = check([Source("instant", "Bank", have)], 60_000, 6)
    assert c.status == status
    assert (c.surplus > 0 or c.gap >= 0) and not (c.surplus and c.gap)


def test_no_spending_and_bad_target() -> None:
    c = check([Source("instant", "Bank", 10)], 0, 6)
    assert c.status == "no_spending" and c.months is None and c.gap == 0
    with pytest.raises(ValueError, match="at least 1"):
        check([], 1, 0)


def test_rules() -> None:
    assert default_target(0) == 6 and default_target(2) == 9
    assert is_liquid_fund("debt", "Debt Scheme - Liquid Fund")
    assert is_liquid_fund("debt", "Debt Scheme - Short Duration Fund")
    assert not is_liquid_fund("debt", "Debt Scheme - Gilt Fund")
    assert not is_liquid_fund("equity", "Liquid")  # not debt


BASE: dict[str, object] = {
    "as_of": date(2026, 12, 10),
    "status": "partial",
    "monthly_expenses": Decimal(48_000),
    "monthly_emis": Decimal(12_000),
    "monthly_need": Decimal(60_000),
    "target_months": 6,
    "target_source": "default",
    "target": Decimal(360_000),
    "have": Decimal(300_000),
    "months_covered": Decimal("5.0"),
    "gap": Decimal(60_000),
    "surplus": Decimal(0),
    "tiers": [],
    "sources": [],
    "not_counted": Decimal(0),
    "notes": [],
}


def out(**kw: object) -> EmergencyOut:
    return EmergencyOut.model_validate(BASE | kw)


def test_headline() -> None:
    assert headline(out()) == (
        "Emergency fund: ₹3,00,000 you can reach within a few days covers 5.0 months of "
        "spending and EMIs (₹60,000 a month), against a target of 6 months (₹3,60,000): "
        "₹60,000 short."
    )
    enough = out(
        status="enough",
        monthly_emis=Decimal(0),
        have=Decimal(400_000),
        months_covered=Decimal("6.7"),
        gap=Decimal(0),
        surplus=Decimal(40_000),
    )
    assert headline(enough).endswith(
        "6.7 months of spending (₹60,000 a month), against a target of 6 months (₹3,60,000): "
        "enough, ₹40,000 above the target."
    )
    none = out(status="no_spending", months_covered=None)
    assert "no spending is imported yet" in headline(none)
