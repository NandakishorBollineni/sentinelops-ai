"""Alert ingestion endpoints.

Webhooks are machine-to-machine: no JWT. Authentication is an HMAC signature over
`timestamp.body` with a secret derived per organization (see app/security/webhooks.py),
so one tenant's secret cannot post into another tenant's incidents.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import _client_meta
from app.core.exceptions import AuthenticationError, ValidationError
from app.db.session import get_db
from app.models.enums import AlertSource
from app.repositories.organization_repository import OrganizationRepository
from app.schemas.alert import IngestionResponse
from app.schemas.common import ErrorResponse
from app.security.webhooks import (
    ORGANIZATION_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    derive_org_secret,
    verify,
)
from app.services.ingestion_service import IngestionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["ingestion"])

MAX_BODY_BYTES = 256 * 1024


@router.post(
    "/{source}",
    response_model=IngestionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Receive an alert from CloudWatch, Prometheus or a generic source",
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def receive_alert(
    source: str,
    request: Request,
    session: Session = Depends(get_db),
) -> IngestionResponse:
    try:
        alert_source = AlertSource(source)
    except ValueError as exc:
        raise ValidationError(
            f"Unknown alert source '{source}'. Use cloudwatch, prometheus or generic.",
            details={"allowed": [item.value for item in AlertSource]},
        ) from exc

    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise ValidationError(
            "The webhook body is too large.", details={"max_bytes": MAX_BODY_BYTES}
        )

    slug = (request.headers.get(ORGANIZATION_HEADER) or "").strip().lower()
    organization = OrganizationRepository(session).get_by_slug(slug) if slug else None
    if organization is None:
        # Same response for "no header" and "unknown slug": the endpoint should not
        # confirm which organizations exist.
        raise AuthenticationError(
            "Unknown organization.", code="webhook_unauthenticated",
            details={"header": ORGANIZATION_HEADER},
        )

    verify(
        secret=derive_org_secret(organization.id),
        timestamp=request.headers.get(TIMESTAMP_HEADER),
        signature=request.headers.get(SIGNATURE_HEADER),
        body=body,
    )

    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError as exc:
        raise ValidationError("The webhook body is not valid JSON.") from exc

    ip, user_agent = _client_meta(request)
    result = IngestionService(session, organization.id).ingest(
        source=alert_source, payload=payload, ip_address=ip, user_agent=user_agent
    )
    return IngestionResponse(
        disposition=result.disposition,
        alert_id=result.alert_id,
        incident_id=result.incident_id,
        incident_reference=result.incident_reference,
        severity=result.severity.value if result.severity else None,
        severity_reason=result.severity_reason,
        note=result.note,
    )
