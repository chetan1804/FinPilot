from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.ml.anomalies import detect_anomalies, find_duplicates, robust_z
from app.ml.types import Txn


def test_robust_z() -> None:
    assert robust_z(100, [10, 11, 9, 10, 12, 10]) > 10
    assert abs(robust_z(10, [10, 11, 9, 10, 12, 10])) < 1


def test_planted_duplicate_detected(asha: list[Txn]) -> None:
    dups = find_duplicates(asha)
    assert any(d.merchant == "swiggy" and d.amount == Decimal("684.00") for d in dups)


def test_planted_electricity_spike_detected(asha: list[Txn]) -> None:
    found = detect_anomalies(asha)
    spikes = [a for a in found if a.merchant == "bescom electricity"]
    assert spikes
    assert spikes[0].amount == Decimal("6840.00")
    assert spikes[0].kind == "unusual_merchant_amount"
    assert "typical" in spikes[0].reason


def test_since_filters_old_findings(asha: list[Txn]) -> None:
    assert all(
        a.posted_at >= date(2026, 9, 1) for a in detect_anomalies(asha, since=date(2026, 9, 1))
    )


def test_low_noise(asha: list[Txn], rohan: list[Txn]) -> None:
    # A year of normal data should not produce a wall of alerts.
    assert len(detect_anomalies(asha)) <= 15
    assert len(detect_anomalies(rohan)) <= 15


def test_transfers_never_flagged(asha: list[Txn]) -> None:
    ids = {t.id for t in asha if t.category_kind == "transfer"}
    assert not any(set(a.transaction_ids) & ids for a in detect_anomalies(asha))


def test_no_duplicates_for_different_amounts() -> None:
    a = Txn(uuid.uuid4(), date(2026, 1, 1), Decimal("-100"), "uber", "uber")
    b = Txn(uuid.uuid4(), date(2026, 1, 1), Decimal("-101"), "uber", "uber")
    assert find_duplicates([a, b]) == []
