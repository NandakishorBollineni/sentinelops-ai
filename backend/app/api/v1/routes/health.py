"""Liveness and readiness.

Liveness answers "is this process alive" and must not touch dependencies.
Readiness answers "can this instance serve traffic" and does touch them, so a
load balancer stops sending requests to an instance with a dead database.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.integrations.infrastructure.factory import get_infrastructure_provider
from app.schemas.common import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=HealthResponse, summary="Liveness probe")
def live() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.api_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/ready", response_model=HealthResponse, summary="Readiness probe")
def ready(response: Response, session: Session = Depends(get_db)) -> HealthResponse:
    settings = get_settings()
    checks: dict[str, object] = {}
    healthy = True

    try:
        session.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok", "dialect": session.bind.dialect.name if session.bind else None}
    except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
        healthy = False
        checks["database"] = {"status": "error", "error": type(exc).__name__}

    provider = get_infrastructure_provider()
    provider_ok = provider.health_check()
    checks["infrastructure_provider"] = {
        "status": "ok" if provider_ok else "not_configured",
        "provider": provider.name,
        "synthetic": provider.synthetic,
    }
    # A missing AWS provider is a degraded feature, not an unhealthy process.
    if not provider_ok and settings.infrastructure_provider == "aws":
        checks["infrastructure_provider"]["status"] = "degraded"

    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if healthy else "degraded",
        service=settings.app_name,
        version=settings.api_version,
        environment=settings.environment,
        checks=checks,
        timestamp=datetime.now(timezone.utc),
    )
