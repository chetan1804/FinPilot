"""Family view headline (ADR-0026)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.schemas.family import FamilyOut, FamilyTotals, MemberSummary
from app.tools.family_tools import headline


def member(name: str, net: int, *, me: bool) -> MemberSummary:
    return MemberSummary(
        name=name, is_me=me, share_id=None if me else uuid.uuid4(), net_worth=Decimal(net),
        assets=Decimal(net), liabilities=Decimal(0), funds_value=Decimal(0),
        funds_invested=Decimal(0), funds_gain=Decimal(0), xirr_pct=None, monthly_emis=Decimal(0),
        emergency_months=None, emergency_status="no_spending",
    )  # fmt: skip


def family(members: list[MemberSummary], emis: int = 0) -> FamilyOut:
    total = Decimal(sum(m.net_worth for m in members))
    return FamilyOut(
        as_of=date(2026, 12, 10), members=members,
        combined=FamilyTotals(net_worth=total, assets=total, liabilities=Decimal(260_000),
                              funds_value=Decimal(900_000), monthly_emis=Decimal(emis)),
        shared_with_me=[], i_share_with=[], notes=[],
    )  # fmt: skip


def test_headline() -> None:
    alone = family([member("Asha", 1_500_000, me=True)])
    assert headline(alone) == (
        "No family member shares their money with you yet, so this is yours alone: net worth "
        "₹15,00,000."
    )
    both = family([member("Asha", 1_500_000, me=True), member("Rohan", 500_000, me=False)], 9_000)
    assert headline(both) == (
        "Family net worth: ₹20,00,000 (Asha ₹15,00,000, Rohan ₹5,00,000), with ₹9,00,000 in "
        "mutual funds and ₹2,60,000 of loans (₹9,000 of EMIs a month)."
    )
