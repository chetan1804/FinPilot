from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.ml.recurring import detect_recurring
from app.ml.types import Txn

AS_OF = date(2026, 12, 10)


def _by_merchant(txns: list[Txn]) -> dict[str, object]:
    return {s.merchant: s for s in detect_recurring(txns, AS_OF)}


def test_netflix_subscription_with_price_hike(asha: list[Txn]) -> None:
    series = _by_merchant(asha)
    netflix = series["netflix"]
    assert netflix.cadence == "monthly"  # type: ignore[attr-defined]
    assert netflix.is_subscription  # type: ignore[attr-defined]
    assert netflix.amount == Decimal("799.00")  # type: ignore[attr-defined]
    changes = netflix.price_changes  # type: ignore[attr-defined]
    assert len(changes) == 1
    assert (changes[0].old_amount, changes[0].new_amount) == (Decimal(649), Decimal(799))
    assert changes[0].change_pct == Decimal("23.11")


def test_subscriptions_found(asha: list[Txn]) -> None:
    subs = {s.merchant for s in detect_recurring(asha, AS_OF) if s.is_subscription}
    assert {"netflix", "spotify", "openai chatgpt subscr"} <= subs
    assert "bmrcl metro recharge" not in subs
    assert "nobroker rent" not in subs  # recurring, but rent is not a subscription


def test_rent_and_bills_are_recurring(asha: list[Txn]) -> None:
    series = _by_merchant(asha)
    assert series["nobroker rent"].cadence == "monthly"  # type: ignore[attr-defined]
    assert not series["bescom electricity"].fixed_amount  # type: ignore[attr-defined]


def test_salary_credits_ignored(asha: list[Txn]) -> None:
    assert all("salary" not in s.merchant for s in detect_recurring(asha, AS_OF))


def test_random_merchants_not_recurring(asha: list[Txn]) -> None:
    merchants = _by_merchant(asha)
    assert "myntra" not in merchants and "decathlon" not in merchants


def test_inactive_when_stopped(asha: list[Txn]) -> None:
    later = detect_recurring(asha, date(2027, 4, 1))
    assert not any(s.active for s in later if s.cadence == "monthly")


def test_needs_three_occurrences() -> None:
    import uuid

    two = [Txn(uuid.uuid4(), date(2026, m, 5), Decimal("-199"), "x", "x") for m in (1, 2)]
    assert detect_recurring(two, AS_OF) == []
