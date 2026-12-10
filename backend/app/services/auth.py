"""Registration, login, token refresh (rotating, with reuse detection) and API tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, ConflictError
from app.core.security import (
    create_token,
    decode_token,
    hash_password,
    hash_token,
    new_opaque_token,
    verify_password,
)
from app.core.settings import Settings
from app.db.models import ApiToken, RefreshToken, User
from app.repositories.users import TokenRepository, UserRepository
from app.schemas.auth import TokenPair

API_TOKEN_PREFIX = "fp_"  # noqa: S105
# Verifying against a dummy hash keeps login timing similar for unknown emails.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.tokens = TokenRepository(session)
        self.settings = settings

    async def register(self, email: str, password: str, display_name: str) -> User:
        if await self.users.by_email(email):
            raise ConflictError("an account with this email already exists", code="email_taken")
        return await self.users.add(
            User(
                email=email.lower(),
                password_hash=hash_password(password),
                display_name=display_name,
                base_currency=self.settings.base_currency,
            )
        )

    async def login(self, email: str, password: str) -> TokenPair:
        user = await self.users.by_email(email)
        if user is None:
            verify_password(password, _DUMMY_HASH)
            raise AuthError("invalid email or password", code="invalid_credentials")
        if not verify_password(password, user.password_hash):
            raise AuthError("invalid email or password", code="invalid_credentials")
        return await self._issue(user.id, family=uuid.uuid4().hex)

    async def refresh(self, refresh_token: str) -> TokenPair:
        claims = decode_token(self.settings, refresh_token, "refresh")
        stored = await self.tokens.refresh_by_hash(hash_token(refresh_token))
        if stored is None or stored.user_id != claims.user_id:
            raise AuthError("unknown refresh token", code="invalid_token")
        if stored.revoked_at is not None:
            # Reuse of a rotated token: assume theft and revoke the whole family.
            await self.tokens.revoke_family(stored.family)
            # Persist the revocation even though the request fails (the error rolls back).
            await self.session.commit()
            raise AuthError("refresh token reuse detected", code="token_reused")
        if stored.expires_at <= datetime.now(UTC):
            raise AuthError("refresh token expired", code="token_expired")
        stored.revoked_at = datetime.now(UTC)
        return await self._issue(stored.user_id, family=stored.family)

    async def logout(self, refresh_token: str) -> None:
        stored = await self.tokens.refresh_by_hash(hash_token(refresh_token))
        if stored is not None:
            await self.tokens.revoke_family(stored.family)

    async def _issue(self, user_id: uuid.UUID, family: str) -> TokenPair:
        access, _ = create_token(self.settings, user_id, "access")
        refresh, claims = create_token(self.settings, user_id, "refresh", family=family)
        await self.tokens.add_refresh(
            RefreshToken(
                user_id=user_id,
                token_hash=hash_token(refresh),
                family=family,
                expires_at=claims.expires_at,
            )
        )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=self.settings.access_token_ttl_seconds,
        )

    # ------------------------------------------------------------------ API tokens (MCP)

    async def create_api_token(
        self, user_id: uuid.UUID, name: str, scopes: list[str]
    ) -> tuple[ApiToken, str]:
        raw = API_TOKEN_PREFIX + new_opaque_token()
        token = await self.tokens.add_api_token(
            ApiToken(user_id=user_id, name=name, token_hash=hash_token(raw), scopes=scopes)
        )
        return token, raw

    async def resolve_api_token(self, raw: str) -> ApiToken:
        token = await self.tokens.api_token_by_hash(hash_token(raw))
        if token is None:
            raise AuthError("invalid API token", code="invalid_token")
        token.last_used_at = datetime.now(UTC)
        return token
