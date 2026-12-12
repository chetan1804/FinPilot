"""Goal planner (ADR-0022) through the API and the tools, on the seeded demo users."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal

import httpx
import pytest

from app.core.settings import Settings
from app.db.models import Goal
from app.db.session import Database
from app.repositories.finance import GoalRepository
from app.schemas.goal_plan import GoalPlanIn
from app.services.goal_planner import GoalPlannerService
from app.tools import ToolContext, ToolRegistry, default_registry
from tests.conftest import register_and_login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
async def db(settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


async def test_asha_goals_from_linked_funds_and_sips(
    db: Database, seeded: dict[str, uuid.UUID]
) -> None:
    registry: ToolRegistry = default_registry()
    res = await registry.invoke("goal_plan_status", {}, ToolContext(user_id=seeded["asha"], db=db))
    assert res.ok and res.data is not None
    goals = {g["name"]: g for g in res.data["goals"]}
    assert set(goals) == {"Daughter's college", "House down payment", "Emergency fund"}
    college, house, emergency = (
        goals["Daughter's college"],
        goals["House down payment"],
        goals["Emergency fund"],
    )
    assert college["linked_funds"] == [
        "Demo Flexi Cap Fund - Direct Growth (synthetic)",
        "Demo Small Cap Fund - Direct Growth (synthetic)",
    ]
    assert Decimal(college["monthly_sip"]) == 8_000  # 5,000 flexi + 3,000 small cap
    assert Decimal(house["monthly_sip"]) == 7_000  # 5,000 index + 2,000 short duration
    assert house["status"] == "on_track" and college["status"] == "behind"
    assert Decimal(college["extra_sip"]) == Decimal(college["required_sip"]) - 8_000
    assert emergency["status"] == "no_date" and emergency["required_sip"] is None
    assert Decimal(emergency["corpus"]) == 210_000
    assert Decimal(res.data["total_current_sip"]) == 15_000
    assert res.data["unlinked_sips"] == []
    head = res.data["headline"]
    assert head.startswith("3 goal(s): ")
    assert "House down payment: on track, ₹" in head

    calc = await registry.invoke(
        "required_sip",
        {"target_amount": "50 lakh", "years": 15, "step_up_pct": 10},
        ToolContext(user_id=seeded["asha"], db=db),
    )
    assert calc.ok and calc.data is not None
    assert calc.data["headline"].startswith("To reach ₹50,00,000 in today's money in 15 years")
    bad = await registry.invoke(
        "required_sip", {"target_amount": 100}, ToolContext(user_id=seeded["asha"], db=db)
    )
    assert not bad.ok


async def test_a_fund_moves_between_goals(db: Database, seeded: dict[str, uuid.UUID]) -> None:
    uid = seeded["rohan"]
    async with db.session(uid) as s:
        extra = await GoalRepository(s).add(
            Goal(user_id=uid, name="Trip", target_amount=Decimal(200_000))
        )
        moved = await GoalPlannerService(s, uid).update(
            extra.id, GoalPlanIn(isins=["inf0demo0001"])
        )
        assert [f.isin for f in moved.linked_funds] == ["INF0DEMO0001"]
        overview = await GoalPlannerService(s, uid).overview()
        car = next(g for g in overview.goals if g.name == "New car")
        assert [f.isin for f in car.linked_funds] == ["INF0DEMO0002"]
        await GoalRepository(s).delete(uid, extra.id)
        restored = next(g for g in (await GoalPlannerService(s, uid).overview()).goals)
        await GoalPlannerService(s, uid).update(
            restored.id, GoalPlanIn(isins=["INF0DEMO0001", "INF0DEMO0002"])
        )


async def test_api_plan_update_and_calculator(client: httpx.AsyncClient) -> None:
    who = await register_and_login(client, "goalplan")
    h = {"Authorization": who["Authorization"]}
    r = await client.post("/goals", json={"name": "Bike", "target_amount": 150000}, headers=h)
    assert r.status_code == 201
    gid = r.json()["id"]
    plan = (await client.get("/goals/plan", headers=h)).json()
    assert plan["goals"][0]["status"] == "no_date" and plan["total_required_sip"] == "0"

    r = await client.put(f"/goals/{gid}/plan", json={"isins": ["INF0DEMO0001"]}, headers=h)
    assert r.status_code == 422 and "not a fund you hold" in r.text
    r = await client.put(
        f"/goals/{gid}/plan",
        json={"target_date": "2029-12-01", "saved_amount": 20000, "step_up_pct": 5},
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "behind" and Decimal(body["required_sip"]) > 0
    assert Decimal(body["step_up_pct"]) == 5 and Decimal(body["corpus"]) == 20_000
    other = uuid.uuid4()
    assert (await client.put(f"/goals/{other}/plan", json={}, headers=h)).status_code == 404

    r = await client.post(
        "/goals/plan/calculate", json={"target_amount": 1000000, "years": 10}, headers=h
    )
    assert r.status_code == 200 and r.json()["months"] == 120
    r = await client.post("/goals/plan/calculate", json={"target_amount": 1000000}, headers=h)
    assert r.status_code == 422
    assert (await client.get("/goals/plan")).status_code == 401
