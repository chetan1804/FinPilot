"""Insurance check endpoints (ADR-0025): the check, the profile and the policies."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.insurance import InsuranceOut, PolicyIn, PolicyOut, ProfileIn
from app.services.insurance import InsuranceService

router = APIRouter(
    prefix="/insurance",
    tags=["insurance"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


@router.get("", response_model=InsuranceOut, summary="Life and health cover against need")
async def check(session: SessionDep, user_id: UserIdDep) -> InsuranceOut:
    return await InsuranceService(session, user_id).check()


@router.put("/profile", response_model=InsuranceOut, summary="Set income, dependents, targets")
async def save_profile(body: ProfileIn, session: SessionDep, user_id: UserIdDep) -> InsuranceOut:
    return await InsuranceService(session, user_id).save_profile(body)


@router.post("/policies", response_model=PolicyOut, status_code=201, summary="Add a policy")
async def add_policy(body: PolicyIn, session: SessionDep, user_id: UserIdDep) -> PolicyOut:
    return await InsuranceService(session, user_id).add(body)


@router.put("/policies/{policy_id}", response_model=PolicyOut, summary="Update a policy")
async def update_policy(
    policy_id: uuid.UUID, body: PolicyIn, session: SessionDep, user_id: UserIdDep
) -> PolicyOut:
    return await InsuranceService(session, user_id).update(policy_id, body)


@router.delete("/policies/{policy_id}", status_code=204, response_class=Response)
async def delete_policy(policy_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> Response:
    await InsuranceService(session, user_id).delete(policy_id)
    return Response(status_code=204)
