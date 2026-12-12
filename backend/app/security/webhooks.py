"""Webhook authentication.

Monitoring systems are not users, so webhooks do not carry a JWT. They carry an
HMAC signature over `timestamp.body` using a secret derived per organization:

    secret = HMAC-SHA256(master_secret, "webhook:" + organization_id)

Deriving per organization means a leaked secret exposes one tenant's ingestion
endpoint, not every tenant's, and it needs no extra table to store. The timestamp
is signed too, so a captured request cannot be replayed outside the tolerance
window.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

SIGNATURE_HEADER = "X-SentinelOps-Signature"
TIMESTAMP_HEADER = "X-SentinelOps-Timestamp"
ORGANIZATION_HEADER = "X-SentinelOps-Organization"


def master_secret() -> str:
    settings = get_settings()
    if settings.webhook_secret:
        return settings.webhook_secret
    # Fallback keeps local development zero-config; production sets an explicit
    # secret (the settings validator already forces a strong jwt_secret there).
    return hmac.new(
        settings.jwt_secret.encode("utf-8"), b"sentinelops-webhook-master", hashlib.sha256
    ).hexdigest()


def derive_org_secret(organization_id: uuid.UUID) -> str:
    return hmac.new(
        master_secret().encode("utf-8"),
        f"webhook:{organization_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256).hexdigest()


def verify(
    *,
    secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    tolerance_seconds: int | None = None,
    now: float | None = None,
) -> None:
    """Raises AuthenticationError on any problem; returns None when valid."""
    if not timestamp or not signature:
        raise AuthenticationError(
            f"Missing {TIMESTAMP_HEADER} or {SIGNATURE_HEADER} header.",
            code="webhook_unauthenticated",
        )
    tolerance = tolerance_seconds if tolerance_seconds is not None else get_settings().webhook_timestamp_tolerance_seconds
    try:
        sent_at = int(timestamp)
    except ValueError as exc:
        raise AuthenticationError("The timestamp header is not a unix timestamp.", code="webhook_unauthenticated") from exc

    current = int(now if now is not None else time.time())
    if abs(current - sent_at) > tolerance:
        raise AuthenticationError(
            "The webhook timestamp is outside the accepted window.",
            code="webhook_replay_rejected",
            details={"tolerance_seconds": tolerance},
        )

    expected = sign(secret, timestamp, body)
    provided = signature.strip()
    if provided.startswith("sha256="):
        provided = provided[7:]
    if not hmac.compare_digest(expected, provided):
        raise AuthenticationError("The webhook signature is not valid.", code="webhook_unauthenticated")
