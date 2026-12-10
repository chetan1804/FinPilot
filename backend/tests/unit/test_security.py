from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import AuthError
from app.core.security import create_token, decode_token, hash_password, hash_token, verify_password
from app.core.settings import Settings

SETTINGS = Settings(jwt_secret="unit-test-secret-unit-test-secret-0123")


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("hunter2-but-longer")
    assert hashed.startswith("$argon2")
    assert verify_password("hunter2-but-longer", hashed)
    assert not verify_password("wrong", hashed)


def test_token_roundtrip() -> None:
    uid = uuid.uuid4()
    token, claims = create_token(SETTINGS, uid, "access")
    decoded = decode_token(SETTINGS, token, "access")
    assert decoded.user_id == uid
    assert decoded.jti == claims.jti


def test_refresh_token_carries_family() -> None:
    token, _ = create_token(SETTINGS, uuid.uuid4(), "refresh", family="fam1")
    assert decode_token(SETTINGS, token, "refresh").family == "fam1"


def test_wrong_token_type_rejected() -> None:
    token, _ = create_token(SETTINGS, uuid.uuid4(), "refresh", family="f")
    with pytest.raises(AuthError):
        decode_token(SETTINGS, token, "access")


def test_expired_token_rejected() -> None:
    past = datetime.now(UTC) - timedelta(days=1)
    token, _ = create_token(SETTINGS, uuid.uuid4(), "access", now=past)
    with pytest.raises(AuthError) as exc:
        decode_token(SETTINGS, token, "access")
    assert exc.value.code == "token_expired"


def test_tampered_token_rejected() -> None:
    token, _ = create_token(SETTINGS, uuid.uuid4(), "access")
    other = Settings(jwt_secret="another-secret-another-secret-012345")
    with pytest.raises(AuthError):
        decode_token(other, token, "access")


def test_hash_token_is_stable_and_opaque() -> None:
    assert hash_token("abc") == hash_token("abc")
    assert "abc" not in hash_token("abc")
