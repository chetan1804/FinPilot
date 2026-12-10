from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, status

from app.api.deps import AnonSessionDep, CurrentUserDep, SessionDep, SettingsDep, UserIdDep
from app.api.errors import ErrorResponse
from app.core.errors import NotFoundError
from app.schemas.auth import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenOut,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])
_errors: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}


@router.post(
    "/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, responses=_errors
)
async def register(
    body: RegisterRequest, session: AnonSessionDep, settings: SettingsDep
) -> UserOut:
    user = await AuthService(session, settings).register(
        body.email, body.password, body.display_name
    )
    return UserOut.model_validate(user)


@router.post("/login", response_model=TokenPair, responses=_errors)
async def login(body: LoginRequest, session: AnonSessionDep, settings: SettingsDep) -> TokenPair:
    return await AuthService(session, settings).login(body.email, body.password)


@router.post("/refresh", response_model=TokenPair, responses=_errors)
async def refresh(
    body: RefreshRequest, session: AnonSessionDep, settings: SettingsDep
) -> TokenPair:
    return await AuthService(session, settings).refresh(body.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: RefreshRequest, session: AnonSessionDep, settings: SettingsDep) -> None:
    await AuthService(session, settings).logout(body.refresh_token)


@router.get("/me", response_model=UserOut, responses=_errors)
async def me(user: CurrentUserDep) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/api-tokens", response_model=ApiTokenCreated, status_code=201)
async def create_api_token(
    body: ApiTokenCreate, session: SessionDep, settings: SettingsDep, user_id: UserIdDep
) -> ApiTokenCreated:
    token, raw = await AuthService(session, settings).create_api_token(
        user_id, body.name, body.scopes
    )
    return ApiTokenCreated(id=token.id, name=token.name, scopes=token.scopes, token=raw)


@router.get("/api-tokens", response_model=list[ApiTokenOut])
async def list_api_tokens(
    session: SessionDep, settings: SettingsDep, user_id: UserIdDep
) -> list[ApiTokenOut]:
    tokens = await AuthService(session, settings).tokens.list_api_tokens(user_id)
    return [ApiTokenOut.model_validate(t) for t in tokens]


@router.delete("/api-tokens/{token_id}", status_code=204)
async def revoke_api_token(
    token_id: uuid.UUID, session: SessionDep, settings: SettingsDep, user_id: UserIdDep
) -> None:
    if not await AuthService(session, settings).tokens.revoke_api_token(user_id, token_id):
        raise NotFoundError("token not found")
