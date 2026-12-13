"""Income tax under the old and new regimes, for a resident individual (ADR-0019).

Modelled, per financial year:

- **New regime** (section 115BAC). FY 2025-26 on: nil to ₹4 lakh, then 5/10/15/20/25% per ₹4 lakh
  band, 30% above ₹24 lakh; standard deduction ₹75,000; rebate under 87A makes tax nil up to
  ₹12 lakh of taxable income, with marginal relief just above. FY 2024-25: nil to ₹3 lakh, then
  5% to 7, 10% to 10, 15% to 12, 20% to 15, 30% above; rebate up to ₹7 lakh. Only the standard
  deduction is allowed (employer NPS under 80CCD(2) is not modelled).
- **Old regime**, below 60 years of age: nil to ₹2.5 lakh, 5% to 5, 20% to 10, 30% above;
  standard deduction ₹50,000; rebate up to ₹12,500 when taxable income is at most ₹5 lakh.
  Deductions: 80C (₹1.5 lakh), 80CCD(1B) (₹50,000), 80D (₹25,000 self and family, ₹25,000 or
  ₹50,000 for parents), 80TTA savings interest (₹10,000), 24(b) home-loan interest (₹2 lakh).
- 4% health and education cess on both.

Not modelled: surcharge (income above ₹50 lakh), HRA exemption, senior-citizen slabs, special-rate
income (capital gains are taxed the same way in both regimes and are left out of the comparison),
and Budget 2026 changes: FY 2026-27 uses the FY 2025-26 rules.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.portfolio.tax import fy_bounds

CESS_PCT = 4.0
LAKH = 100_000

Slabs = Sequence[tuple[float, float]]  # (upper limit of the band or inf, rate %)

_NEW_2025: Slabs = (
    (4 * LAKH, 0), (8 * LAKH, 5), (12 * LAKH, 10), (16 * LAKH, 15), (20 * LAKH, 20),
    (24 * LAKH, 25), (float("inf"), 30),
)  # fmt: skip
_NEW_2024: Slabs = (
    (3 * LAKH, 0), (7 * LAKH, 5), (10 * LAKH, 10), (12 * LAKH, 15), (15 * LAKH, 20),
    (float("inf"), 30),
)  # fmt: skip
_OLD: Slabs = ((2.5 * LAKH, 0), (5 * LAKH, 5), (10 * LAKH, 20), (float("inf"), 30))

#: section -> yearly cap under the old regime (80D parents is set per profile)
LIMITS: Mapping[str, float] = {
    "80C": 150_000,
    "80CCD1B": 50_000,
    "80D_self": 25_000,
    "80D_parents": 25_000,
    "80TTA": 10_000,
    "24B": 200_000,
}
SECTION_LABELS: Mapping[str, str] = {
    "80C": "80C (EPF, PPF, ELSS, life insurance, tuition, home-loan principal)",
    "80CCD1B": "80CCD(1B) (own NPS contribution)",
    "80D_self": "80D (health insurance for self and family)",
    "80D_parents": "80D (health insurance for parents)",
    "80TTA": "80TTA (savings account interest)",
    "24B": "24(b) (interest on a home loan for a house you live in)",
}
SECTIONS = tuple(LIMITS)


@dataclass(frozen=True)
class RegimeRules:
    fy: str
    slabs: Slabs
    standard_deduction: float
    rebate_limit: float  # taxable income up to which 87A applies
    rebate_max: float
    marginal_relief: bool  # new regime: tax may not exceed income above the rebate limit


def rules(fy: str, regime: str) -> RegimeRules:
    start, _ = fy_bounds(fy)  # validates the format
    if regime == "old":
        return RegimeRules(fy, _OLD, 50_000, 5 * LAKH, 12_500, marginal_relief=False)
    if regime != "new":
        raise ValueError(f"regime must be old or new, got {regime!r}")
    if start.year >= 2025:
        return RegimeRules(fy, _NEW_2025, 75_000, 12 * LAKH, 60_000, marginal_relief=True)
    if start.year == 2024:
        return RegimeRules(fy, _NEW_2024, 75_000, 7 * LAKH, 25_000, marginal_relief=True)
    raise ValueError("NetFinMantra models income tax from FY 2024-25 onwards")


def slab_tax(taxable: float, slabs: Slabs) -> float:
    tax, lower = 0.0, 0.0
    for upper, rate in slabs:
        if taxable <= lower:
            break
        tax += (min(taxable, upper) - lower) * rate / 100
        lower = upper
    return tax


def marginal_rate(taxable: float, slabs: Slabs) -> float:
    return next(rate for upper, rate in slabs if taxable <= upper)


@dataclass(frozen=True)
class Profile:
    salary: float  # gross salary for the year
    other_income: float = 0.0  # interest and other income taxed at slab
    savings_interest: float = 0.0  # part of other_income eligible for 80TTA
    parents_senior: bool = False


@dataclass
class RegimeResult:
    regime: str
    gross_income: float
    standard_deduction: float
    deductions: dict[str, float]  # section -> amount allowed (after caps)
    taxable: float
    slab_tax: float
    rebate: float
    cess: float
    tax: float  # payable, including cess
    marginal_rate_pct: float
    notes: list[str] = field(default_factory=list)


def caps(profile: Profile) -> dict[str, float]:
    out = dict(LIMITS)
    if profile.parents_senior:
        out["80D_parents"] = 50_000
    return out


def compute(
    fy: str, regime: str, profile: Profile, claimed: Mapping[str, float] | None = None
) -> RegimeResult:
    """Tax for one regime. ``claimed`` is what the user paid per section; caps apply here."""
    r = rules(fy, regime)
    gross = max(0.0, profile.salary) + max(0.0, profile.other_income)
    std = min(r.standard_deduction, max(0.0, profile.salary))
    allowed: dict[str, float] = {}
    if regime == "old":
        cap = caps(profile)
        paid = dict(claimed or {})
        paid["80TTA"] = paid.get("80TTA", 0.0) + max(0.0, profile.savings_interest)
        for section in SECTIONS:
            amount = min(max(0.0, paid.get(section, 0.0)), cap[section])
            if amount > 0:
                allowed[section] = amount
    taxable = max(0.0, gross - std - sum(allowed.values()))
    taxable = math_floor_10(taxable)
    base = slab_tax(taxable, r.slabs)
    rebate = 0.0
    notes: list[str] = []
    if taxable <= r.rebate_limit:
        rebate = min(base, r.rebate_max)
    elif r.marginal_relief and base > taxable - r.rebate_limit:
        rebate = base - (taxable - r.rebate_limit)
        notes.append("marginal relief under 87A applied")
    after = base - rebate
    cess = after * CESS_PCT / 100
    if gross > 50 * LAKH:
        notes.append("surcharge on income above ₹50 lakh is not included")
    return RegimeResult(
        regime=regime,
        gross_income=gross,
        standard_deduction=std,
        deductions=allowed,
        taxable=taxable,
        slab_tax=base,
        rebate=rebate,
        cess=cess,
        tax=after + cess,
        marginal_rate_pct=marginal_rate(taxable, r.slabs) if after > 0 else 0.0,
        notes=notes,
    )


def math_floor_10(value: float) -> float:
    """Taxable income is rounded down to a multiple of ₹10 (section 288A)."""
    return float(int(value // 10) * 10)


@dataclass(frozen=True)
class Comparison:
    old: RegimeResult
    new: RegimeResult
    better: str  # old | new | same
    saving: float  # how much less the better regime costs
    breakeven_deductions: float | None  # old-regime deductions at which both cost the same


def compare(fy: str, profile: Profile, claimed: Mapping[str, float] | None = None) -> Comparison:
    old = compute(fy, "old", profile, claimed)
    new = compute(fy, "new", profile, claimed)
    diff = old.tax - new.tax
    better = "same" if abs(diff) < 1 else ("new" if diff > 0 else "old")
    return Comparison(old, new, better, abs(diff), breakeven(fy, profile, new.tax))


def breakeven(fy: str, profile: Profile, target: float) -> float | None:
    """Total old-regime deductions (beyond the standard deduction and 80TTA) needed for the old
    regime to cost no more than ``target``. None if even the maximum allowed doesn't get there."""
    cap = caps(profile)
    ceiling = sum(v for k, v in cap.items() if k != "80TTA")

    def old_tax(total: float) -> float:
        return _old_with_total(fy, profile, total)

    if old_tax(0) <= target:
        return 0.0
    if old_tax(ceiling) > target:
        return None
    lo, hi = 0.0, ceiling
    for _ in range(60):
        mid = (lo + hi) / 2
        if old_tax(mid) <= target:
            hi = mid
        else:
            lo = mid
    return math_ceil_100(hi)


def _old_with_total(fy: str, profile: Profile, total: float) -> float:
    """Old-regime tax with ``total`` of deductions, ignoring how it splits across sections."""
    r = rules(fy, "old")
    gross = profile.salary + profile.other_income
    std = min(r.standard_deduction, profile.salary)
    tta = min(profile.savings_interest, LIMITS["80TTA"])
    taxable = math_floor_10(max(0.0, gross - std - tta - total))
    base = slab_tax(taxable, r.slabs)
    rebate = min(base, r.rebate_max) if taxable <= r.rebate_limit else 0.0
    return (base - rebate) * (1 + CESS_PCT / 100)


def math_ceil_100(value: float) -> float:
    return float(-(-int(value) // 100) * 100)
