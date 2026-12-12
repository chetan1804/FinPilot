"""Income tax rules and deduction detection (ADR-0019)."""

from __future__ import annotations

from datetime import date

import pytest

from app.taxes.deductions import (
    BankTxn,
    FundTxn,
    detect_bank,
    detect_elss,
    estimate_salary,
    is_savings_interest,
)
from app.taxes.income import (
    Profile,
    breakeven,
    compare,
    compute,
    math_floor_10,
    rules,
    slab_tax,
)

L = 100_000


# ------------------------------------------------------------------ slabs and rebate


@pytest.mark.parametrize(
    ("fy", "salary", "want"),
    [
        ("2025-26", 12.75 * L, 0),  # taxable exactly 12 lakh: rebate makes it nil
        ("2025-26", 13 * L, 26_000),  # marginal relief: tax = 25,000 above 12 lakh, + cess
        ("2025-26", 20 * L, 192_400),  # 20k + 40k + 60k + 65k = 1,85,000 + 4% cess
        ("2024-25", 7.75 * L, 0),  # FY 2024-25: rebate up to 7 lakh
        ("2024-25", 10.75 * L, 52_000),  # 3-7 lakh 5% + 7-10 lakh 10% = 50,000 + 4% cess
    ],
)
def test_new_regime(fy: str, salary: float, want: float) -> None:
    assert compute(fy, "new", Profile(salary)).tax == pytest.approx(want)


def test_old_regime_caps_and_rebate() -> None:
    # 10 lakh salary, 2 lakh claimed under 80C (capped at 1.5): taxable 8 lakh
    r = compute("2025-26", "old", Profile(10 * L), {"80C": 200_000})
    assert r.deductions == {"80C": 150_000} and r.taxable == 800_000
    assert r.tax == pytest.approx((12_500 + 60_000) * 1.04)
    # taxable at most 5 lakh: rebate makes it nil
    assert compute("2025-26", "old", Profile(6 * L), {"80C": 50_000}).tax == 0
    # parents over 60 lift the 80D parents cap to 50,000
    claimed = {"80D_parents": 60_000}
    assert compute("2025-26", "old", Profile(20 * L), claimed).deductions["80D_parents"] == 25_000
    senior = compute("2025-26", "old", Profile(20 * L, parents_senior=True), claimed)
    assert senior.deductions["80D_parents"] == 50_000
    # savings interest: 80TTA up to 10,000, and it counts as income
    r = compute("2025-26", "old", Profile(20 * L, 15_000, 15_000))
    assert r.gross_income == 2_015_000 and r.deductions == {"80TTA": 10_000}
    # deductions never apply in the new regime
    assert compute("2025-26", "new", Profile(20 * L), {"80C": 150_000}).deductions == {}


def test_helpers_and_validation() -> None:
    assert slab_tax(0, rules("2025-26", "new").slabs) == 0
    assert math_floor_10(123_457.9) == 123_450
    with pytest.raises(ValueError, match="FY 2024-25 onwards"):
        rules("2023-24", "new")
    with pytest.raises(ValueError, match="old or new"):
        rules("2025-26", "middle")
    assert "surcharge" in " ".join(compute("2025-26", "new", Profile(60 * L)).notes)


def test_compare_and_breakeven() -> None:
    c = compare("2025-26", Profile(20 * L), {"80C": 150_000})
    assert c.better == "new" and c.saving == pytest.approx(c.old.tax - c.new.tax)
    # at 20 lakh even 4.5 lakh of deductions leaves the old regime dearer
    assert c.breakeven_deductions is None
    # at 7 lakh the new regime is nil and the old regime needs deductions to reach nil too
    low = compare("2025-26", Profile(7 * L))
    assert low.better == "new" and low.new.tax == 0
    need = breakeven("2025-26", Profile(7 * L), 0)
    assert need is not None
    assert compute("2025-26", "old", Profile(7 * L), {"80C": need}).tax == 0
    assert compute("2025-26", "old", Profile(7 * L), {"80C": need - 200}).tax > 0
    # old regime wins in FY 2024-25 for 10 lakh with full deductions
    full = {"80C": 150_000, "80CCD1B": 50_000, "80D_self": 25_000, "24B": 200_000}
    c = compare("2024-25", Profile(10 * L), full)
    assert c.better == "old"
    assert compare("2025-26", Profile(0)).better == "same"


# ------------------------------------------------------------------ detection


def _bank(desc: str, amount: float, cat: str | None = None) -> BankTxn:
    return BankTxn(f"txn:{desc}", date(2026, 5, 1), amount, desc, cat)


def test_detect_bank_payments() -> None:
    txns = [
        _bank("LIC PREMIUM 123", -23_560),
        _bank("STAR HEALTH INSURANCE RENEWAL", -18_000),
        _bank("NEFT PPF A/C DEPOSIT", -50_000),
        _bank("UPI/PROTEAN CRA NPS", -20_000),
        _bank("DPS SCHOOL FEE Q1", -40_000),
        _bank("UPI/SWIGGY", -450),
        _bank("LIC REFUND", 1_000),  # credits never count
    ]
    found = {(d.section, d.label, d.amount) for d in detect_bank(txns)}
    assert found == {
        ("80C", "Life insurance premium", 23_560),
        ("80D_self", "Health insurance premium", 18_000),
        ("80C", "PPF deposit", 50_000),
        ("80CCD1B", "NPS contribution", 20_000),
        ("80C", "Tuition fees", 40_000),
    }


def test_detect_elss_and_interest_and_salary() -> None:
    funds = [
        FundTxn("mf:1", date(2026, 6, 1), 50_000, "Demo ELSS Tax Saver Fund", "ELSS", True),
        FundTxn("mf:2", date(2026, 6, 1), 5_000, "Demo Flexi Cap Fund", None, True),
        FundTxn("mf:3", date(2026, 7, 1), 9_000, "Demo ELSS Tax Saver Fund", None, False),
    ]  # fmt: skip
    assert [(d.key, d.amount) for d in detect_elss(funds)] == [("mf:1", 50_000)]
    assert is_savings_interest(_bank("SB INT PD:QTR", 812, "Interest"))
    assert not is_savings_interest(_bank("SALARY", 100_000, "Salary"))
    assert estimate_salary([_bank("X", -10)]) is None
    salary = [
        BankTxn("a", date(2026, 4, 1), 145_000, "NEFT SALARY", "Salary"),
        BankTxn("b", date(2026, 5, 1), 145_000, "NEFT SALARY", "Salary"),
        BankTxn("c", date(2026, 5, 20), 10_000, "NEFT SALARY ARREARS", "Salary"),
    ]
    est = estimate_salary(salary)
    assert est is not None and est.months_seen == 2 and est.annual == 150_000 * 12
