from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ApiToken, RefreshToken, User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.s.get(User, user_id)

    async def by_email(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.lower())
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add(self, user: User) -> User:
        self.s.add(user)
        await self.s.flush()
        return user

    async def bump_data_version(self, user_id: uuid.UUID) -> None:
        await self.s.execute(
            update(User).where(User.id == user_id).values(data_version=User.data_version + 1)
        )

    async def data_version(self, user_id: uuid.UUID) -> int:
        value = await self.s.scalar(select(User.data_version).where(User.id == user_id))
        return int(value or 0)


class TokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def add_refresh(self, token: RefreshToken) -> None:
        self.s.add(token)
        await self.s.flush()

    async def refresh_by_hash(self, token_hash: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def revoke_family(self, family: str) -> None:
        await self.s.execute(
            update(RefreshToken)
            .where(RefreshToken.family == family, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )

    async def add_api_token(self, token: ApiToken) -> ApiToken:
        self.s.add(token)
        await self.s.flush()
        return token

    async def api_token_by_hash(self, token_hash: str) -> ApiToken | None:
        stmt = select(ApiToken).where(
            ApiToken.token_hash == token_hash, ApiToken.revoked_at.is_(None)
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def list_api_tokens(self, user_id: uuid.UUID) -> list[ApiToken]:
        stmt = (
            select(ApiToken)
            .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
            .order_by(ApiToken.created_at)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def revoke_api_token(self, user_id: uuid.UUID, token_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            update(ApiToken)
            .where(ApiToken.id == token_id, ApiToken.user_id == user_id)
            .values(revoked_at=datetime.now(UTC))
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]
