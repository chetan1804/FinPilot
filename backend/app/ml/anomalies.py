"""Anomaly detection: robust z-scores per category and merchant, IsolationForest over simple
features, and duplicate-charge detection. Every finding carries a human-readable reason."""

from __future__ import annotations

import math
import statistics
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import pairwise

import numpy as np
from sklearn.ensemble import IsolationForest

from app.core.money import q
from app.ml.types import Txn

ROBUST_Z_THRESHOLD = 3.5
MIN_SAMPLES_CATEGORY = 8
MIN_SAMPLES_MERCHANT = 6
MIN_ANOMALY_AMOUNT = Decimal(500)
DUPLICATE_WINDOW_DAYS = 2
MIN_RATIO_MERCHANT = 3.0  # also require the amount to be this many times the merchant median
MIN_RATIO_CATEGORY = 3.0


@dataclass
class Anomaly:
    kind: str  # "unusual_amount" | "unusual_merchant_amount" | "duplicate" | "outlier_pattern"
    transaction_ids: list[uuid.UUID]
    posted_at: date
    merchant: str
    amount: Decimal
    score: float
    baseline: Decimal | None
    reason: str
    category: str | None = None
    extra: dict[str, object] = field(default_factory=dict)


def robust_z(value: float, values: list[float]) -> float:
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    if mad == 0:
        mad = statistics.fmean(abs(v - med) for v in values) or 1.0
        return (value - med) / (1.253314 * mad)
    return 0.6745 * (value - med) / mad


def _robust(
    txns: list[Txn], key: str, min_samples: int, kind: str, since: date | None
) -> list[Anomaly]:
    """Robust z-score within a group. Category-level checks only rare merchants (frequent ones are
    judged against their own history), so a pricier bill never looks odd next to a cheaper one."""
    merchant_counts = Counter(t.merchant for t in txns)
    min_ratio = MIN_RATIO_CATEGORY if key == "category" else MIN_RATIO_MERCHANT
    groups: dict[str, list[Txn]] = defaultdict(list)
    for t in txns:
        k = t.category if key == "category" else t.merchant
        if k:
            groups[k].append(t)
    found: list[Anomaly] = []
    for group, items in groups.items():
        if len(items) < min_samples:
            continue
        for t in items:
            if since and t.posted_at < since:
                continue
            if key == "category" and merchant_counts[t.merchant] >= MIN_SAMPLES_MERCHANT:
                continue
            others = [float(o.spend) for o in items if o.id != t.id]
            z = robust_z(float(t.spend), others)
            median = statistics.median(others)
            if (
                z >= ROBUST_Z_THRESHOLD
                and t.spend >= MIN_ANOMALY_AMOUNT
                and float(t.spend) >= min_ratio * median
            ):
                base = q(Decimal(str(median)))
                label = "category" if key == "category" else "merchant"
                found.append(
                    Anomaly(
                        kind=kind,
                        transaction_ids=[t.id],
                        posted_at=t.posted_at,
                        merchant=t.merchant,
                        amount=t.spend,
                        score=round(z, 2),
                        baseline=base,
                        category=t.category,
                        reason=(
                            f"₹{t.spend} is {round(float(t.spend) / float(base), 1)}x the typical "
                            f"₹{base} for this {label} ({group}); robust z = {z:.1f}"
                        ),
                    )
                )
    return found


def find_duplicates(txns: list[Txn], since: date | None = None) -> list[Anomaly]:
    found: list[Anomaly] = []
    ordered = sorted(
        (t for t in txns if t.amount < 0), key=lambda t: (t.merchant, t.amount, t.posted_at)
    )
    for a, b in pairwise(ordered):
        if (
            a.merchant == b.merchant
            and a.amount == b.amount
            and 0 <= (b.posted_at - a.posted_at).days <= DUPLICATE_WINDOW_DAYS
            and (since is None or b.posted_at >= since)
        ):
            found.append(
                Anomaly(
                    kind="duplicate",
                    transaction_ids=[a.id, b.id],
                    posted_at=b.posted_at,
                    merchant=a.merchant,
                    amount=b.spend,
                    score=1.0,
                    baseline=None,
                    category=a.category,
                    reason=(
                        f"Two charges of ₹{b.spend} at {a.merchant} within "
                        f"{(b.posted_at - a.posted_at).days} day(s): possible duplicate payment"
                    ),
                )
            )
    return found


def isolation_outliers(
    txns: list[Txn], since: date | None = None, contamination: float = 0.01, seed: int = 7
) -> list[Anomaly]:
    spend = [t for t in txns if t.is_spend]
    if len(spend) < 50:
        return []
    freq = Counter(t.merchant for t in spend)
    cat_median: dict[str | None, float] = {}
    by_cat: dict[str | None, list[float]] = defaultdict(list)
    for t in spend:
        by_cat[t.category].append(float(t.spend))
    for c, vals in by_cat.items():
        cat_median[c] = statistics.median(vals)
    features = np.array(
        [
            [
                math.log1p(float(t.spend)),
                t.posted_at.day / 31.0,
                math.log1p(freq[t.merchant]),
                math.log1p(float(t.spend) / (cat_median[t.category] or 1.0)),
            ]
            for t in spend
        ]
    )
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=seed)
    labels = model.fit_predict(features)
    scores = model.score_samples(features)
    found: list[Anomaly] = []
    for t, label, score in zip(spend, labels, scores, strict=True):
        if (
            label == -1
            and t.spend >= MIN_ANOMALY_AMOUNT * 4
            and (since is None or t.posted_at >= since)
        ):
            found.append(
                Anomaly(
                    kind="outlier_pattern",
                    transaction_ids=[t.id],
                    posted_at=t.posted_at,
                    merchant=t.merchant,
                    amount=t.spend,
                    score=round(float(-score), 3),
                    baseline=q(Decimal(str(cat_median[t.category]))),
                    category=t.category,
                    reason=(
                        f"Unusual combination of amount (₹{t.spend}), merchant frequency and "
                        f"timing compared with your history (IsolationForest)"
                    ),
                )
            )
    return found


def detect_anomalies(txns: list[Txn], since: date | None = None) -> list[Anomaly]:
    """All detectors, de-duplicated by transaction (strongest signal wins)."""
    spend = [t for t in txns if t.is_spend]
    findings = (
        find_duplicates(spend, since)
        + _robust(spend, "merchant", MIN_SAMPLES_MERCHANT, "unusual_merchant_amount", since)
        + _robust(spend, "category", MIN_SAMPLES_CATEGORY, "unusual_amount", since)
        + isolation_outliers(spend, since)
    )
    priority = {
        "duplicate": 0,
        "unusual_merchant_amount": 1,
        "unusual_amount": 2,
        "outlier_pattern": 3,
    }
    seen: set[uuid.UUID] = set()
    result: list[Anomaly] = []
    for a in sorted(findings, key=lambda a: (priority[a.kind], -a.score)):
        if a.kind != "duplicate" and any(i in seen for i in a.transaction_ids):
            continue
        seen.update(a.transaction_ids)
        result.append(a)
    result.sort(key=lambda a: a.posted_at, reverse=True)
    return result
