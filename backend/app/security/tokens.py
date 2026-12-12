"""JWT access tokens.

Claims: sub (user id), org (active organization, absent before org selection),
role, typ, jti, iat, exp. The organization lives in the token rather than in a
header so a client cannot ask for another tenant's data by editing a header, and
every request re-validates membership against the database anyway.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

TOKEN_TYPE = "access"


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    organization_id: uuid.UUID | None
    role: str | None
    jti: str
    expires_at: datetime


def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
    role: str | None = None,
    ttl_minutes: int | None = None,
) -> tuple[str, int]:
    settings = get_settings()
    ttl = ttl_minutes if ttl_minutes is not None else settings.access_token_ttl_minutes
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ttl)
    payload = {
        "sub": str(user_id),
        "org": str(organization_id) if organization_id else None,
        "role": role,
        "typ": TOKEN_TYPE,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, ttl * 60


def decode_access_token(token: str) -> TokenClaims:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "iat", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Your session has expired. Sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("That token is not valid.") from exc

    if payload.get("typ") != TOKEN_TYPE:
        raise AuthenticationError("That token is not valid.")

    try:
        user_id = uuid.UUID(str(payload["sub"]))
        organization_id = uuid.UUID(payload["org"]) if payload.get("org") else None
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("That token is not valid.") from exc

    return TokenClaims(
        user_id=user_id,
        organization_id=organization_id,
        role=payload.get("role"),
        jti=str(payload.get("jti", "")),
        expires_at=datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
    )
