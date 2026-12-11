"""What-if projection maths, checked against closed forms and hand-computed values."""

from __future__ import annotations

import pytest

from app.sim.projections import (
    PrepayInputs,
    SipInputs,
    amortize,
    effective_monthly,
    emi,
    monthly_rate,
    prepay_vs_invest,
    real_value,
    sip,
)

BASE = PrepayInputs(
    loan_outstanding=3_000_000,
    loan_rate_pct=8.5,
    remaining_months=180,
    lump_sum=200_000,
    expected_return_pct=12,
    years=10,
)


def _with(**kw: object) -> PrepayInputs:
    return PrepayInputs(**{**BASE.__dict__, **kw})


# ------------------------------------------------------------------ EMI and amortization


def test_emi_matches_standard_calculators() -> None:
    # ₹50L at 8.5% for 20 years: ₹43,391 is the figure every bank calculator shows
    assert emi(5_000_000, 8.5, 240) == pytest.approx(43_391.16, abs=0.01)


def test_zero_rate_emi_is_straight_division() -> None:
    assert emi(120_000, 0, 12) == pytest.approx(10_000)


def test_amortization_closes_on_schedule_and_interest_is_the_excess_paid() -> None:
    p, rate, n = 2_000_000, 9.0, 120
    payment = emi(p, rate, n)
    a = amortize(p, rate, payment)
    assert a.months == n
    assert a.total_interest == pytest.approx(payment * n - p, abs=1)
    assert a.balances[-1] == 0


def test_payment_below_interest_never_closes() -> None:
    with pytest.raises(ValueError, match="never closes"):
        amortize(1_000_000, 12, 9_000)  # monthly interest is 10,000


# ------------------------------------------------------------------ prepay vs invest


def test_prepaying_shortens_the_loan_and_saves_interest() -> None:
    r = prepay_vs_invest(BASE)
    assert r.new_emi == pytest.approx(r.current_emi)
    assert 0 < r.months_after_prepay < 180
    assert r.months_saved == 180 - r.months_after_prepay
    assert r.interest_saved == pytest.approx(
        r.interest_full_term_no_prepay - r.interest_full_term_prepay
    )
    assert r.interest_saved > 0


def test_reduce_emi_keeps_tenure_and_lowers_the_instalment() -> None:
    r = prepay_vs_invest(_with(mode="reduce_emi"))
    assert r.new_emi == pytest.approx(emi(2_800_000, 8.5, 180))
    assert r.months_after_prepay == 180
    assert r.months_saved == 0


def test_both_options_spend_the_same_cash_every_month() -> None:
    r = prepay_vs_invest(_with(years=20, mode="reduce_emi"))
    budget = r.current_emi * r.horizon_months
    for path, start, lump in (
        (r.prepay, BASE.loan_outstanding - BASE.lump_sum, 0.0),
        (r.invest, BASE.loan_outstanding, BASE.lump_sum),
    ):
        loan_paid = sum(_payments(path.balances, start))
        assert loan_paid + (path.invested - lump) == pytest.approx(budget, rel=1e-6)


def _payments(balances: list[float], start: float) -> list[float]:
    """Loan payments implied by consecutive balances: previous * (1 + i) - current."""
    i = monthly_rate(BASE.loan_rate_pct)
    out, prev = [], start
    for b in balances:
        out.append(prev * (1 + i) - b if prev > 0 else 0.0)
        prev = b
    return out


def test_breakeven_is_the_loans_effective_annual_rate() -> None:
    # Without taxes, prepaying earns exactly the loan rate; investing wins only above its
    # effective annual equivalent, (1 + 8.5%/12)^12 - 1 = 8.839%.
    r = prepay_vs_invest(BASE)
    assert r.breakeven_return_pct == pytest.approx(((1 + 0.085 / 12) ** 12 - 1) * 100, abs=0.01)


@pytest.mark.parametrize(("ret", "winner"), [(12.0, "invest"), (6.0, "prepay")])
def test_winner_flips_around_the_breakeven(ret: float, winner: str) -> None:
    r = prepay_vs_invest(_with(expected_return_pct=ret))
    m = r.horizon_months
    invest_ahead = r.invest.net_worth(m) > r.prepay.net_worth(m)
    assert invest_ahead is (winner == "invest")


def test_prepaying_the_whole_loan_closes_it_immediately() -> None:
    r = prepay_vs_invest(_with(lump_sum=3_000_000))
    assert r.months_after_prepay == 0
    assert r.new_emi == 0
    assert r.interest_saved == pytest.approx(r.interest_full_term_no_prepay)
    # the whole EMI goes into investments from month one
    assert r.prepay.invested == pytest.approx(r.current_emi * r.horizon_months)


def test_given_emi_overrides_the_derived_one() -> None:
    r = prepay_vs_invest(_with(current_emi=35_000))
    assert r.current_emi == 35_000
    assert r.months_after_prepay < 180


def test_yearly_series_has_one_point_per_year() -> None:
    r = prepay_vs_invest(BASE)
    years = r.yearly()
    assert [y for y, _, _ in years] == list(range(1, 11))


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"lump_sum": 0}, "lump_sum"),
        ({"lump_sum": 4_000_000}, "lump_sum"),
        ({"loan_rate_pct": 45}, "loan_rate_pct"),
        ({"remaining_months": 0}, "remaining_months"),
        ({"years": 50}, "years"),
        ({"inflation_pct": 20}, "inflation_pct"),
    ],
)
def test_rejects_impossible_inputs(bad: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        prepay_vs_invest(_with(**bad))


# ------------------------------------------------------------------ SIP


def test_sip_at_zero_return_is_just_the_cash_put_in() -> None:
    r = sip(SipInputs(monthly_amount=10_000, expected_return_pct=0, years=5))
    assert r.final.invested == pytest.approx(600_000)
    assert r.final.value == pytest.approx(600_000)


def test_sip_matches_the_annuity_closed_form() -> None:
    r = sip(SipInputs(monthly_amount=10_000, expected_return_pct=12, years=10))
    i = effective_monthly(12)
    closed = 10_000 * ((1 + i) ** 120 - 1) / i
    assert r.final.value == pytest.approx(closed, rel=1e-9)


def test_step_up_raises_the_contribution_every_year() -> None:
    r = sip(SipInputs(monthly_amount=10_000, expected_return_pct=0, years=3, annual_step_up_pct=10))
    assert r.final.invested == pytest.approx(12 * (10_000 + 11_000 + 12_100))


def test_lump_sum_only_compounds_annually() -> None:
    r = sip(SipInputs(monthly_amount=0, initial_lump_sum=100_000, expected_return_pct=10, years=2))
    assert r.final.value == pytest.approx(121_000, rel=1e-9)


def test_real_value_discounts_for_inflation() -> None:
    assert real_value(110, 10, 1) == pytest.approx(100)
