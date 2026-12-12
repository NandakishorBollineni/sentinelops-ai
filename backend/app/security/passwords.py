"""Password hashing.

bcrypt with a per-password salt. Cost factor comes from settings so tests can
drop it to 4 (fast) while production stays at 12. Verification is constant-time
inside bcrypt and never raises on a malformed stored hash: it returns False and
lets the caller decide, because a corrupt hash must not 500 the login endpoint.
"""

from __future__ import annotations

import logging

import bcrypt

from app.core.config import get_settings

logger = logging.getLogger(__name__)

BCRYPT_MAX_BYTES = 72


class PasswordTooLongError(ValueError):
    pass


def hash_password(password: str, *, rounds: int | None = None) -> str:
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_BYTES:
        raise PasswordTooLongError("password exceeds 72 bytes; bcrypt would truncate it")
    cost = rounds if rounds is not None else get_settings().bcrypt_rounds
    return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=cost)).decode("ascii")


def verify_password(password: str, hashed_password: str) -> bool:
    if not hashed_password:
        return False
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed_password.encode("ascii"))
    except (ValueError, TypeError):
        logger.warning("password_hash_unreadable")
        return False


def needs_rehash(hashed_password: str) -> bool:
    """True when the stored hash uses a lower cost than the current setting."""
    try:
        cost = int(hashed_password.split("$")[2])
    except (IndexError, ValueError):
        return True
    return cost < get_settings().bcrypt_rounds
