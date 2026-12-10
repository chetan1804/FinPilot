"""Password hashing (argon2) and JWT access/refresh tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.errors import AuthError
from app.core.settings import Settings

_hasher = PasswordHash((Argon2Hasher(),))

TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _hasher.verify(password, hashed)


def hash_token(token: str) -> str:
    """Refresh tokens and API tokens are stored as sha256 digests, never in plain text."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    token_type: TokenType
    jti: str
    family: str | None
    expires_at: datetime


def create_token(
    settings: Settings,
    user_id: uuid.UUID,
    token_type: TokenType,
    *,
    family: str | None = None,
    now: datetime | None = None,
) -> tuple[str, TokenClaims]:
    now = now or datetime.now(UTC)
    ttl = (
        settings.access_token_ttl_seconds
        if token_type == "access"  # noqa: S105
        else settings.refresh_token_ttl_seconds
    )
    claims = TokenClaims(
        user_id=user_id,
        token_type=token_type,
        jti=uuid.uuid4().hex,
        family=family,
        expires_at=now + timedelta(seconds=ttl),
    )
    payload: dict[str, object] = {
        "sub": str(user_id),
        "typ": token_type,
        "jti": claims.jti,
        "iat": int(now.timestamp()),
        "exp": int(claims.expires_at.timestamp()),
    }
    if family is not None:
        payload["fam"] = family
    token = jwt.encode(
        payload, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return token, claims


def decode_token(settings: Settings, token: str, expected: TokenType) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "typ", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("token expired", code="token_expired") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("invalid token", code="invalid_token") from exc
    if payload.get("typ") != expected:
        raise AuthError("wrong token type", code="invalid_token")
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AuthError("invalid token subject", code="invalid_token") from exc
    return TokenClaims(
        user_id=user_id,
        token_type=expected,
        jti=str(payload["jti"]),
        family=payload.get("fam"),
        expires_at=datetime.fromtimestamp(int(payload["exp"]), UTC),
    )
