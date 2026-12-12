"""Goal planner maths, the required-SIP calculator and the code-written headlines (ADR-0022)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.errors import ValidationFailedError
from app.schemas.goal_plan import GoalPlanner, GoalPlanOut, SipCalcIn
from app.services.goal_planner import add_months, calculate, sip_schedule
from app.sim.goals import (
    GoalInputs,
    grow,
    inflate,
    months_to_reach,
    months_until,
    plan,
    required_sip,
    sip_value,
)
from app.sim.projections import SipInputs, sip
from app.tools.goal_tools import calc_headline, goal_line, status_headline

TODAY = date(2026, 12, 12)


def test_months_and_inflation() -> None:
    assert months_until(TODAY, date(2027, 12, 12)) == 12
    assert months_until(TODAY, date(2027, 12, 11)) == 11  # a partial month doesn't count
    assert months_until(TODAY, date(2026, 1, 1)) == 0
    assert inflate(100, 6, 24) == pytest.approx(112.36)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


def test_sip_value_matches_the_what_if_projection() -> None:
    ours = sip_value(10_000, 12, 120, 10)
    theirs = sip(SipInputs(10_000, 12, 10, annual_step_up_pct=10)).final.value
    assert ours == pytest.approx(theirs)


def test_required_sip_is_the_inverse() -> None:
    need = required_sip(5_000_000, 200_000, 12, 180, 10)
    assert sip_value(need, 12, 180, 10) + grow(200_000, 12, 180) == pytest.approx(5_000_000)
    assert required_sip(100, 1_000, 12, 12) == 0.0  # the corpus alone gets there
    assert required_sip(1_000, 100, 12, 0) == float("inf")
    assert required_sip(1_000_000, 0, 12, 120, 10) < required_sip(1_000_000, 0, 12, 120, 0)


def test_months_to_reach_chases_an_inflating_target() -> None:
    assert months_to_reach(100, 6, 100, 0, 12) == 0
    assert months_to_reach(1_000_000, 6, 0, 0, 12) is None  # nothing going in, never
    m = months_to_reach(1_000_000, 6, 0, 10_000, 12)
    assert m is not None and sip_value(10_000, 12, m) >= inflate(1_000_000, 6, m)
    assert sip_value(10_000, 12, m - 1) < inflate(1_000_000, 6, m - 1)


def inputs(**kw: object) -> GoalInputs:
    base: dict[str, object] = {
        "target_today": 1_000_000.0,
        "target_date": date(2031, 12, 12),
        "corpus": 0.0,
        "monthly_sip": 0.0,
        "return_pct": 12.0,
        "inflation_pct": 6.0,
    }
    return GoalInputs(**(base | kw))  # type: ignore[arg-type]


def test_plan_statuses() -> None:
    behind = plan(inputs(monthly_sip=5_000), TODAY)
    assert behind.status == "behind" and behind.months == 60
    assert behind.extra_sip == pytest.approx(behind.required_sip - 5_000)
    assert behind.target_future == pytest.approx(inflate(1_000_000, 6, 60))
    on_track = plan(inputs(monthly_sip=behind.required_sip + 1), TODAY)
    assert on_track.status == "on_track" and on_track.extra_sip == 0
    close = plan(inputs(monthly_sip=behind.required_sip * 0.93), TODAY)
    assert close.status == "close"
    assert plan(inputs(corpus=2_000_000), TODAY).status == "reached"
    assert plan(inputs(target_date=date(2026, 12, 1)), TODAY).status == "overdue"
    undated = plan(inputs(target_date=None, corpus=700_000), TODAY)
    assert (undated.status, undated.months, undated.funded_pct) == ("no_date", None, 70.0)


def test_calculator() -> None:
    by_years = calculate(SipCalcIn(target_amount="50 lakh", years=15, step_up_pct=10), TODAY)
    assert by_years.months == 180 and by_years.target_today == 5_000_000
    assert by_years.required_sip < by_years.required_sip_no_step_up < by_years.last_year_sip
    total, _ = sip_schedule(float(by_years.required_sip), 180, 10)
    assert float(by_years.total_invested) == pytest.approx(total, rel=1e-4)
    by_date = calculate(SipCalcIn(target_amount=100_000, target_date=date(2027, 12, 12)), TODAY)
    assert by_date.months == 12
    with pytest.raises(ValidationFailedError):
        calculate(SipCalcIn(target_amount=100_000, target_date=date(2026, 12, 31)), TODAY)
    with pytest.raises(ValidationError):
        SipCalcIn(target_amount=100_000)
    with pytest.raises(ValidationError):
        SipCalcIn(target_amount=100_000, years=5, target_date=date(2030, 1, 1))


def goal(**kw: object) -> GoalPlanOut:
    base: dict[str, object] = {
        "id": uuid.uuid4(),
        "name": "House",
        "target_amount": Decimal(700_000),
        "target_date": date(2031, 11, 1),
        "saved_amount": Decimal(0),
        "funds_value": Decimal(270_202),
        "corpus": Decimal(270_202),
        "monthly_sip": Decimal(7_000),
        "inflation_pct": Decimal(6),
        "expected_return_pct": Decimal(10),
        "step_up_pct": Decimal(0),
        "months_left": 58,
        "target_future": Decimal(927_705),
        "projected": Decimal(941_953),
        "required_sip": Decimal(6_806),
        "extra_sip": Decimal(0),
        "progress_pct": Decimal("101.5"),
        "funded_pct": Decimal("38.6"),
        "status": "on_track",
        "reach_date": date(2031, 9, 10),
        "linked_funds": [],
    }
    return GoalPlanOut(**(base | kw))  # type: ignore[arg-type]


def test_headlines() -> None:
    assert goal_line(goal()) == (
        "House: on track, ₹9,41,953 projected by Nov 2031 against ₹9,27,705 needed, "
        "with ₹7,000 a month going in."
    )
    behind = goal(status="behind", required_sip=Decimal(9_000), extra_sip=Decimal(2_000))
    assert goal_line(behind) == (
        "House: behind, needs ₹9,000 a month to reach ₹9,27,705 by Nov 2031; ₹7,000 a month "
        "goes in now, ₹2,000 short."
    )
    assert "no target date" in goal_line(goal(status="no_date", target_date=None))
    assert "already funded" in goal_line(goal(status="reached"))
    assert "date has passed" in goal_line(goal(status="overdue"))
    overview = GoalPlanner(
        as_of=TODAY, goals=[goal(), behind], total_required_sip=Decimal(15_806),
        total_current_sip=Decimal(14_000), total_extra_sip=Decimal(2_000), unlinked_sips=[],
        unlinked_value=Decimal(0), notes=[],
    )  # fmt: skip
    assert status_headline(overview).startswith(
        "2 goal(s): 1 on track, 1 behind. Together they need ₹15,806 a month against ₹14,000"
        " going in now; the goals that are short need ₹2,000 a month more in all."
    )
    empty = overview.model_copy(update={"goals": []})
    assert status_headline(empty) == "No savings goals are set up yet."
    calc = calculate(SipCalcIn(target_amount=5_000_000, years=15, step_up_pct=10), TODAY)
    text = calc_headline(calc)
    assert text.startswith("To reach ₹50,00,000 in today's money in 15 years (₹1,19,82,791")
    assert f"invest ₹{calc.required_sip:,}"[:12] in text and "raised 10" in text
