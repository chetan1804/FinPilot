"""FastAPI dependencies: settings, DB sessions under the user's RLS context, auth, rate limits."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, ForbiddenError, RateLimitedError
from app.core.ratelimit import RateLimiter
from app.core.security import decode_token
from app.core.settings import Settings
from app.db.models import User
from app.db.session import Database
from app.repositories.usage import UsageRepository
from app.services.auth import API_TOKEN_PREFIX, AuthService

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
DbDep = Annotated[Database, Depends(get_db)]


async def anon_session(db: DbDep) -> AsyncIterator[AsyncSession]:
    """A session with no user context (only non-RLS tables are visible)."""
    async with db.session() as session:
        yield session


async def current_user_id(
    request: Request,
    settings: SettingsDep,
    db: DbDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> uuid.UUID:
    token = creds.credentials if creds else request.cookies.get("fp_access")
    if not token:
        raise AuthError("missing bearer token")
    if token.startswith(API_TOKEN_PREFIX):
        async with db.session() as session:
            api_token = await AuthService(session, settings).resolve_api_token(token)
            user_id = api_token.user_id
    else:
        user_id = decode_token(settings, token, "access").user_id
    request.state.user_id = user_id
    return user_id


UserIdDep = Annotated[uuid.UUID, Depends(current_user_id)]


async def user_session(db: DbDep, user_id: UserIdDep) -> AsyncIterator[AsyncSession]:
    """A unit of work scoped to the authenticated user via RLS."""
    async with db.session(user_id) as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(user_session)]
AnonSessionDep = Annotated[AsyncSession, Depends(anon_session)]


async def current_user(session: SessionDep, user_id: UserIdDep) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise AuthError("user no longer exists")
    return user


CurrentUserDep = Annotated[User, Depends(current_user)]


async def require_admin(user: CurrentUserDep) -> User:
    if not user.is_admin:
        raise ForbiddenError("admin only")
    return user


def rate_limit(bucket: str) -> object:
    async def _check(request: Request, user_id: UserIdDep, settings: SettingsDep) -> None:
        limiter: RateLimiter = request.app.state.rate_limiter
        limit = settings.rate_limit_chat if bucket == "chat" else settings.rate_limit_default
        await limiter.hit(str(user_id), bucket, limit)

    return Depends(_check)


def ai_budget() -> object:
    """Refuse a new AI request once the user's calls today have used the daily cap."""

    async def _check(user_id: UserIdDep, settings: SettingsDep, db: DbDep) -> None:
        cap = settings.ai_daily_budget_usd
        if cap is None:
            return
        midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        async with db.session(user_id) as session:
            spent = await UsageRepository(session).cost_since(user_id, midnight)
        if spent >= cap:
            raise RateLimitedError(
                "You've reached today's AI usage limit. It resets at midnight UTC "
                "(5:30 am IST); everything else in the app still works.",
                code="daily_ai_limit",
            )

    return Depends(_check)
