"""Retirement planner maths and the code-written headline (ADR-0023)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.retirement import AgeOption, RetirementPlanIn, RetirementStatusOut
from app.sim.goals import grow, inflate, sip_value
from app.sim.retirement import (
    Asset,
    RetirementInputs,
    corpus_needed,
    months_lasting,
    plan,
)
from app.tools.retirement_tools import headline, num


def test_corpus_needed_lasts_exactly_that_long() -> None:
    need = corpus_needed(100_000, 6, 7, 300)
    assert months_lasting(need * 1.0001, 100_000, 6, 7, 600) == 300
    assert months_lasting(need * 0.98, 100_000, 6, 7, 600) < 300  # type: ignore[operator]
    # with returns equal to inflation the corpus is just the undiscounted withdrawals
    assert corpus_needed(1_000, 6, 6, 120) == pytest.approx(120_000)
    assert months_lasting(10**12, 1_000, 6, 7, 120) is None


def inputs(**kw: object) -> RetirementInputs:
    base: dict[str, object] = {
        "age": 34,
        "retire_age": 58,
        "life_expectancy": 85,
        "monthly_expenses": 80_000.0,
        "inflation_pct": 6.0,
        "pre_return_pct": 12.0,
        "post_return_pct": 7.0,
        "monthly_sip": 10_000.0,
        "assets": (Asset(600_000, 8.25), Asset(200_000, 12)),
    }
    return RetirementInputs(**(base | kw))  # type: ignore[arg-type]


def test_plan_projects_and_sizes_the_gap() -> None:
    p = plan(inputs())
    assert (p.months_to_retire, p.months_in_retirement) == (288, 324)
    assert p.expenses_at_retirement == pytest.approx(inflate(80_000, 6, 288))
    assert p.corpus_needed == pytest.approx(corpus_needed(p.expenses_at_retirement, 6, 7, 324))
    assert p.corpus_future == pytest.approx(grow(600_000, 8.25, 288) + grow(200_000, 12, 288))
    assert p.projected == pytest.approx(p.corpus_future + sip_value(10_000, 12, 288))
    assert p.status == "behind" and p.extra_sip == pytest.approx(p.required_sip - 10_000)
    # paying the required SIP gets exactly there
    exact = plan(inputs(monthly_sip=p.required_sip))
    assert exact.projected == pytest.approx(p.corpus_needed)
    assert exact.lasts_until_age == pytest.approx(85, abs=0.1)
    assert plan(inputs(monthly_sip=p.required_sip * 1.01)).status == "on_track"
    assert plan(inputs(monthly_sip=p.required_sip * 0.95)).status == "close"
    rich = plan(inputs(assets=(Asset(5e8, 8),)))
    assert rich.status == "reached" and rich.required_sip == 0 and rich.lasts_until_age is None
    retired = plan(inputs(age=62, retire_age=60, assets=(Asset(5e7, 7),)))
    assert retired.status == "retired" and retired.months_to_retire == 0
    assert retired.months_in_retirement == 23 * 12
    assert plan(inputs(retire_age=50)).corpus_needed < p.corpus_needed * 1.2


def test_plan_input_validation() -> None:
    assert RetirementPlanIn(birth_year=1990).retire_age == 60
    with pytest.raises(ValidationError):
        RetirementPlanIn(birth_year=1990, retire_age=70, life_expectancy=65)
    with pytest.raises(ValidationError):
        RetirementPlanIn(birth_year=1900)
    assert (
        RetirementPlanIn(birth_year=1990, monthly_contribution="10k").monthly_contribution == 10_000
    )


def status(**kw: object) -> RetirementStatusOut:
    base: dict[str, object] = {
        "as_of": date(2026, 12, 12),
        "status": "behind",
        "age": 34,
        "retire_age": 58,
        "life_expectancy": 85,
        "years_to_retire": 24,
        "monthly_expenses": Decimal(82_779),
        "expenses_source": "spending",
        "expenses_at_retirement": Decimal(335_167),
        "corpus_needed": Decimal(95_959_171),
        "corpus_today": Decimal(1_289_600),
        "corpus_future": Decimal(9_462_804),
        "monthly_sip": Decimal(9_600),
        "projected": Decimal(30_194_728),
        "required_sip": Decimal(40_052),
        "extra_sip": Decimal(30_452),
        "progress_pct": Decimal("31.5"),
        "lasts_until_age": Decimal("66.2"),
        "inflation_pct": Decimal("6.00"),
        "pre_return_pct": Decimal("12.00"),
        "post_return_pct": Decimal("7.00"),
        "step_up_pct": Decimal("5.00"),
        "sources": [],
        "options": [
            AgeOption(
                retire_age=53,
                corpus_needed=Decimal(83_103_372),
                projected=Decimal(1),
                required_sip=Decimal(69_973),
                status="behind",
            ),
            AgeOption(
                retire_age=58,
                corpus_needed=Decimal(95_959_171),
                projected=Decimal(1),
                required_sip=Decimal(40_052),
                status="behind",
            ),
        ],
        "plan": None,
        "notes": [],
    }
    return RetirementStatusOut(**(base | kw))


def test_headline() -> None:
    assert headline(status()) == (
        "Retiring at 58 in 24 years needs about ₹9,59,59,171, to pay ₹3,35,167 a month then "
        "(₹82,779 in today's money) until 85. Counted: ₹12,89,600 saved today and ₹9,600 a "
        "month going in, projected to ₹3,01,94,728 (31.5%): behind. SIPs are assumed to rise 5% "
        "a year. Reaching it needs ₹40,052 a month in all, ₹30,452 more than now. At this pace "
        "the money lasts to about age 66. Retiring instead at 53, ₹8,31,03,372 (₹69,973 a month)."
    )
    on_track = headline(status(status="on_track", extra_sip=Decimal(0), lasts_until_age=None))
    assert "on track" in on_track and "more than now" not in on_track and "past age 100" in on_track
    assert headline(status(status="not_set_up", monthly_expenses=Decimal(67_533))) == (
        "No retirement plan yet. Your average monthly spending is ₹67,533. Add your birth year "
        "on the Retirement page."
    )
    assert num(Decimal("7.10")) == "7.1" and num(Decimal("5.00")) == "5"
