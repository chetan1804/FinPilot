"""What-if simulator endpoints (ADR-0016): the same deterministic maths the agent's tools use, so
the UI can re-run a scenario instantly when the user changes an assumption. No LLM involved."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.core.errors import ValidationFailedError
from app.schemas.simulation import PrepayVsInvest, SipProjection
from app.tools.base import ToolError
from app.tools.simulation_tools import PrepayArgs, SipArgs, build_prepay_vs_invest, build_sip

router = APIRouter(
    prefix="/simulate",
    tags=["simulate"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)


@router.post("/prepay-vs-invest", response_model=PrepayVsInvest)
async def prepay_vs_invest(body: PrepayArgs, user_id: UserIdDep) -> PrepayVsInvest:
    try:
        return build_prepay_vs_invest(body)
    except ToolError as exc:
        raise ValidationFailedError(exc.message) from exc


@router.post("/sip", response_model=SipProjection)
async def sip(body: SipArgs, user_id: UserIdDep) -> SipProjection:
    try:
        return build_sip(body)
    except ToolError as exc:
        raise ValidationFailedError(exc.message) from exc
