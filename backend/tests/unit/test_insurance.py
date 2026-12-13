"""Insurance check (ADR-0025): cover against need, and the headline."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.insurance.cover import Policy, health_check, life_check, yearly_premium
from app.schemas.insurance import (
    HealthOut,
    InsuranceOut,
    LifeOut,
    PolicyIn,
    ProfileIn,
    Suggestion,
)
from app.tools.insurance_tools import headline

TERM = Policy("term", 10_000_000, 1_150, "monthly")
ENDOWMENT = Policy("life", 500_000, 23_560, "yearly")
ACCIDENT = Policy("accident", 2_500_000, 1_000, "yearly")
JOB_HEALTH = Policy("health", 500_000, 0, "yearly", employer=True)
OWN_HEALTH = Policy("health", 1_000_000, 18_000, "yearly")


def test_life_need_is_income_years_plus_loans_less_savings() -> None:
    c = life_check([TERM, ACCIDENT], 1_500_000, 10, 2_000_000, 3_000_000, dependents=2)
    assert (c.income_part, c.need, c.have) == (15_000_000, 14_000_000, 10_000_000)
    assert c.status == "short" and c.gap == 4_000_000 and c.share == pytest.approx(10 / 14)
    close = life_check([TERM, ENDOWMENT], 1_200_000, 10, 0, 1_000_000, dependents=1)
    assert close.status == "close" and close.have == 10_500_000  # accident never counts
    assert life_check([TERM], 900_000, 10, 0, 0, 1).status == "covered"
    assert life_check([], 900_000, 10, 0, 0, 1).status == "none"
    rich = life_check([], 1_000_000, 10, 0, 20_000_000, 1)
    assert rich.status == "covered" and rich.need == 0 and rich.share is None


def test_life_cover_not_needed_without_dependents_or_loans() -> None:
    assert life_check([TERM], 2_000_000, 10, 0, 0, dependents=0).status == "not_needed"
    assert life_check([], 2_000_000, 10, 500_000, 0, dependents=0).status == "none"  # a loan
    assert life_check([], None, 10, 0, 0, dependents=2).status == "no_income"


def test_health_cover_flags_employer_only_plans() -> None:
    assert health_check([], 1_000_000).status == "none"
    short = health_check([JOB_HEALTH], 1_000_000)
    assert short.status == "short" and short.gap == 500_000 and short.employer == 500_000
    assert health_check([Policy("health", 1_000_000, 0, "yearly", True)], 1_000_000).status == (
        "employer_only"
    )
    both = health_check([JOB_HEALTH, OWN_HEALTH], 1_000_000)
    assert both.status == "covered" and both.personal == 1_000_000


def test_yearly_premium_by_frequency() -> None:
    assert yearly_premium(TERM) == 13_800
    assert yearly_premium(Policy("health", 1, 5_000, "half_yearly")) == 10_000
    assert yearly_premium(Policy("health", 1, 2_000, "quarterly")) == 8_000


def test_inputs_are_validated() -> None:
    assert PolicyIn(kind="term", name="T", cover="1 crore").cover == Decimal(10_000_000)
    with pytest.raises(ValidationError):
        PolicyIn(kind="car", name="T", cover=1)
    with pytest.raises(ValidationError):
        PolicyIn(kind="term", name="T", cover=0)
    with pytest.raises(ValidationError):
        ProfileIn(dependents=-1)


def _check(**over: object) -> InsuranceOut:
    base: dict[str, object] = {
        "as_of": date(2026, 12, 10),
        "profile": ProfileIn(dependents=2),
        "income": Decimal(1_740_000),
        "income_source": "estimated",
        "policies": [],
        "life": LifeOut(status="short", need=Decimal(14_827_523), income_part=Decimal(17_400_000),
                        loans=Decimal(317_514), savings=Decimal(2_889_991),
                        have=Decimal(10_000_000), gap=Decimal(4_827_523),
                        share_pct=Decimal("67.4")),
        "health": HealthOut(status="short", target=Decimal(1_000_000), personal=Decimal(0),
                            employer=Decimal(500_000), gap=Decimal(500_000)),
        "yearly_premiums": Decimal(13_800),
        "premiums_pct_income": Decimal("0.8"),
        "suggestions": [Suggestion(kind="life", name="LIC Premium", premium=Decimal(23_560),
                                   last_paid=date(2026, 3, 25), times=1)],
        "notes": [],
    }  # fmt: skip
    return InsuranceOut.model_validate({**base, **over})


def test_headline_states_cover_need_and_found_premiums() -> None:
    assert headline(_check()) == (
        "Life cover: ₹1,00,00,000 against about ₹1,48,27,523 needed (10 years of income at "
        "₹17,40,000, plus loans ₹3,17,514, less savings ₹28,89,991): short. "
        "It covers 67.4% of the need; ₹48,27,523 more cover would close the gap. "
        "Health cover: ₹5,00,000 through your employer against a ₹10,00,000 target: "
        "₹5,00,000 short, and the employer part ends with the job. "
        "Premiums: ₹13,800 a year (0.8% of income). "
        "Already paid from your bank but not added as a policy, so their cover isn't counted: "
        "LIC Premium ₹23,560 (paid 25 Mar 2026)."
    )
    none = _check(
        life=LifeOut(status="none", need=Decimal(9_000_000), income_part=Decimal(9_000_000),
                     loans=Decimal(0), savings=Decimal(0), have=Decimal(0),
                     gap=Decimal(9_000_000), share_pct=Decimal(0)),
        health=HealthOut(status="none", target=Decimal(500_000), personal=Decimal(0),
                         employer=Decimal(0), gap=Decimal(500_000)),
        income=Decimal(900_000), yearly_premiums=Decimal(0), suggestions=[],
    )  # fmt: skip
    assert headline(none) == (
        "Life cover: none yet, while about ₹90,00,000 is needed (10 years of income at "
        "₹9,00,000). Health cover: none against a ₹5,00,000 target: none yet."
    )
    fine = _check(
        life=LifeOut(status="not_needed", need=Decimal(0), income_part=Decimal(0),
                     loans=Decimal(0), savings=Decimal(0), have=Decimal(0), gap=Decimal(0),
                     share_pct=None),
        health=HealthOut(status="employer_only", target=Decimal(500_000), personal=Decimal(0),
                         employer=Decimal(500_000), gap=Decimal(0)),
        suggestions=[],
    )  # fmt: skip
    assert headline(fine).startswith("Life cover: no one is recorded as relying on your income")
    assert "all of it ends when you leave the job" in headline(fine)
    assert headline(_check(life=fine.life.model_copy(update={"status": "no_income"}))).startswith(
        "Life cover: add your annual income"
    )


def test_a_past_premium_date_rolls_forward() -> None:
    from app.services.insurance import next_due

    on = date(2026, 12, 10)
    assert next_due(date(2026, 12, 9), "monthly", on) == date(2027, 1, 9)
    assert next_due(date(2026, 3, 31), "quarterly", on) == date(2026, 12, 31)
    assert next_due(date(2026, 12, 10), "yearly", on) == date(2026, 12, 10)
    assert next_due(None, "yearly", on) is None
