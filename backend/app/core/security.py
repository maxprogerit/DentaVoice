"""Passwords (argon2id) and session tokens (JWT, HS256, carried in an httpOnly cookie).

Spring analogue: PasswordEncoder (Argon2PasswordEncoder) + a stateless JWT filter.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

_hasher = PasswordHasher()
# Hash of a random string: verifying against it keeps login timing similar for unknown emails.
_DUMMY_HASH = _hasher.hash("dentavoice-timing-equalizer")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def issue_token(
    user_id: UUID,
    clinic_id: UUID,
    role: str,
    *,
    purpose: str = "session",
    ttl: timedelta | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "cid": str(clinic_id),
        "role": role,
        "pur": purpose,
        "iat": now,
        "exp": now + (ttl or timedelta(hours=s.session_hours)),
        **(extra or {}),
    }
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def decode_token(token: str, purpose: str = "session") -> dict[str, Any] | None:
    try:
        claims: dict[str, Any] = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return claims if claims.get("pur") == purpose else None
