"""Goal planner endpoints (ADR-0022): every goal's required SIP and progress, the plan behind a
goal, and a stateless required-SIP calculator."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.clock import today
from app.schemas.goal_plan import GoalPlanIn, GoalPlanner, GoalPlanOut, SipCalcIn, SipCalcOut
from app.services.goal_planner import GoalPlannerService, calculate

router = APIRouter(
    prefix="/goals",
    tags=["goal planner"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.get("/plan", response_model=GoalPlanner, summary="Every goal's required SIP and progress")
async def overview(session: SessionDep, user_id: UserIdDep) -> GoalPlanner:
    return await GoalPlannerService(session, user_id).overview()


@router.post("/plan/calculate", response_model=SipCalcOut, summary="Required SIP for an amount")
async def calculator(body: SipCalcIn, user_id: UserIdDep) -> SipCalcOut:
    return calculate(body, today())


@router.put("/{goal_id}/plan", response_model=GoalPlanOut, summary="Change a goal's plan")
async def update_plan(
    goal_id: uuid.UUID, body: GoalPlanIn, session: SessionDep, user_id: UserIdDep
) -> GoalPlanOut:
    return await GoalPlannerService(session, user_id).update(goal_id, body)
