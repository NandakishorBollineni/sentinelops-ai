"""Alert ingestion: normalize, deduplicate, correlate, then create or attach.

The order matters and is deliberate:

1. **Parse** the provider payload into one normalized alert. An alarm recovering
   (OK state) is recorded but opens nothing.
2. **Idempotency** on (source, provider_alert_id). SNS retries and Alertmanager
   repeats are the same alert and must not become a second incident.
3. **Deduplicate** on fingerprint inside the dedup window: the same alarm firing
   again is the same incident, so the alert attaches and the count goes up.
4. **Correlate** on service inside the correlation window: a different alarm about
   a service that already has an open incident attaches to it, and escalates the
   severity if the new alert is more severe. Correlation is not causation, so the
   timeline records it as a correlation, never as a root cause.
5. **Create** only when none of the above applies.

Every path writes an `alerts` row, an `incident_events` row when it touches an
incident, and an audit row. One transaction per request.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import get_request_id
from app.core.exceptions import ValidationError
from app.models.alert import Alert
from app.models.enums import (
    ActorType,
    AlertDisposition,
    AlertSource,
    IncidentEventType,
    IncidentSeverity,
    IncidentSource,
    IncidentStatus,
)
from app.models.incident import Incident
from app.repositories.alert_repository import AlertRepository
from app.repositories.audit_repository import AuditRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.service_repository import ServiceRepository
from app.services.alert_parsers import NormalizedAlert, parse
from app.services.severity import (
    DEFAULT_SEVERITY,
    is_more_severe,
    severity_for_cloudwatch,
    severity_for_generic,
    severity_for_prometheus,
)

logger = logging.getLogger(__name__)

SOURCE_TO_INCIDENT_SOURCE = {
    AlertSource.CLOUDWATCH: IncidentSource.CLOUDWATCH,
    AlertSource.PROMETHEUS: IncidentSource.PROMETHEUS,
    AlertSource.GENERIC: IncidentSource.WEBHOOK,
}


@dataclass(frozen=True)
class IngestionResult:
    disposition: AlertDisposition
    alert_id: uuid.UUID
    incident_id: uuid.UUID | None
    incident_reference: str | None
    severity: IncidentSeverity | None
    severity_reason: str | None
    note: str | None = None


class IngestionService:
    def __init__(self, session: Session, organization_id: uuid.UUID) -> None:
        if organization_id is None:
            raise ValueError("IngestionService requires an organization_id")
        self.session = session
        self.organization_id = organization_id
        self.alerts = AlertRepository(session, organization_id)
        self.incidents = IncidentRepository(session, organization_id)
        self.services = ServiceRepository(session, organization_id)
        self.audit = AuditRepository(session, organization_id)

    # -- severity -----------------------------------------------------
    def _severity(self, alert: NormalizedAlert) -> tuple[IncidentSeverity, str]:
        if alert.source is AlertSource.CLOUDWATCH:
            return severity_for_cloudwatch(alert.severity_hint, alert.labels.get("metric"))
        if alert.source is AlertSource.PROMETHEUS:
            return severity_for_prometheus(alert.severity_hint)
        return severity_for_generic(alert.severity_hint)

    # -- main entry point ---------------------------------------------
    def ingest(
        self,
        *,
        source: AlertSource,
        payload: object,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> IngestionResult:
        settings = get_settings()
        alert = parse(source, payload)

        if alert is None:
            # A recovery notification: recorded, no incident. This is the one path
            # that stores an alert with no incident, and the disposition says so.
            row = self.alerts.create(
                source=source,
                provider_alert_id=self._recovery_id(source, payload),
                fingerprint="0" * 32,
                title="Recovery notification",
                description=None,
                severity_hint=None,
                service_ref=None,
                observed_at=datetime.now(timezone.utc),
                disposition=AlertDisposition.REJECTED,
                incident_id=None,
                raw_payload={"payload": payload} if isinstance(payload, dict) else {},
            )
            self.audit.record(
                action="alert.rejected",
                actor_type="system",
                resource_type="alert",
                resource_id=str(row.id),
                request_id=get_request_id(),
                ip_address=ip_address,
                user_agent=user_agent,
                context={"source": source.value, "reason": "not an alarm state"},
            )
            self.session.commit()
            return IngestionResult(
                disposition=AlertDisposition.REJECTED,
                alert_id=row.id,
                incident_id=None,
                incident_reference=None,
                severity=None,
                severity_reason=None,
                note="Not an alarm state; recorded and ignored.",
            )

        # 2. idempotency
        existing = self.alerts.get_by_provider_id(source, alert.provider_alert_id)
        if existing is not None:
            self.session.commit()
            incident = self.incidents.get(existing.incident_id) if existing.incident_id else None
            return IngestionResult(
                disposition=AlertDisposition.DUPLICATE,
                alert_id=existing.id,
                incident_id=existing.incident_id,
                incident_reference=incident.reference if incident else None,
                severity=incident.severity if incident else None,
                severity_reason=None,
                note="This alert id was already received; nothing changed.",
            )

        severity, reason = self._severity(alert)
        service = self._resolve_service(alert.service_ref)
        now = datetime.now(timezone.utc)

        try:
            # 3. deduplication
            duplicate_of = self.incidents.find_open_by_fingerprint(
                alert.fingerprint, since=now - timedelta(minutes=settings.dedup_window_minutes)
            )
            if duplicate_of is not None:
                return self._attach(
                    alert, duplicate_of, severity, reason, AlertDisposition.DUPLICATE,
                    IncidentEventType.ALERT_DUPLICATE,
                    note=f"Duplicate of {duplicate_of.reference} within the dedup window.",
                    ip_address=ip_address, user_agent=user_agent,
                )

            # 4. correlation
            if service is not None:
                correlated = self.incidents.find_open_for_service(
                    service.id, since=now - timedelta(minutes=settings.correlation_window_minutes)
                )
                if correlated is not None:
                    return self._attach(
                        alert, correlated, severity, reason, AlertDisposition.CORRELATED,
                        IncidentEventType.ALERT_CORRELATED,
                        note=(
                            f"Correlated with {correlated.reference}: same service, "
                            "different alert. Correlation is not causation."
                        ),
                        ip_address=ip_address, user_agent=user_agent,
                    )

            # 5. create
            return self._create(alert, severity, reason, service, ip_address, user_agent)
        except IntegrityError:
            # Two identical webhooks raced. The unique constraint picked a winner;
            # report the loser as a duplicate instead of failing the caller.
            self.session.rollback()
            existing = self.alerts.get_by_provider_id(source, alert.provider_alert_id)
            if existing is None:
                raise
            incident = self.incidents.get(existing.incident_id) if existing.incident_id else None
            return IngestionResult(
                disposition=AlertDisposition.DUPLICATE,
                alert_id=existing.id,
                incident_id=existing.incident_id,
                incident_reference=incident.reference if incident else None,
                severity=incident.severity if incident else None,
                severity_reason=None,
                note="A concurrent identical alert won the race; this one was recorded as a duplicate.",
            )

    # -- paths --------------------------------------------------------
    def _resolve_service(self, service_ref: str | None):
        if not service_ref:
            return None
        by_name = self.services.get_by_name(service_ref)
        if by_name is not None:
            return by_name
        return self.services.get_by_provider_ref(service_ref)

    def _create(
        self,
        alert: NormalizedAlert,
        severity: IncidentSeverity,
        reason: str,
        service,
        ip_address: str | None,
        user_agent: str | None,
    ) -> IngestionResult:
        incident = self.incidents.create(
            title=alert.title,
            severity=severity,
            status=IncidentStatus.DETECTED,
            source=SOURCE_TO_INCIDENT_SOURCE[alert.source],
            description=alert.description,
            service_id=service.id if service else None,
            detected_at=alert.observed_at,
            created_by_user_id=None,
            labels={"alert_fingerprint": alert.fingerprint, **alert.labels},
        )
        incident.fingerprint = alert.fingerprint
        incident.last_alert_at = datetime.now(timezone.utc)
        incident.alert_count = 1

        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.CREATED,
            actor_type=ActorType.SYSTEM,
            to_status=IncidentStatus.DETECTED,
            message=f"Incident opened from {alert.source.value} alert.",
            payload={
                "severity": severity.value,
                "severity_reason": reason,
                "alert_source": alert.source.value,
                "provider_alert_id": alert.provider_alert_id,
            },
        )
        row = self.alerts.create(
            source=alert.source,
            provider_alert_id=alert.provider_alert_id,
            fingerprint=alert.fingerprint,
            title=alert.title,
            description=alert.description,
            severity_hint=alert.severity_hint,
            service_ref=alert.service_ref,
            observed_at=alert.observed_at,
            disposition=AlertDisposition.CREATED_INCIDENT,
            incident_id=incident.id,
            raw_payload=alert.raw,
        )
        self.audit.record(
            action="alert.ingested",
            actor_type="system",
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            ip_address=ip_address,
            user_agent=user_agent,
            context={
                "source": alert.source.value,
                "severity": severity.value,
                "severity_reason": reason,
                "disposition": AlertDisposition.CREATED_INCIDENT.value,
                "reference": incident.reference,
            },
        )
        self.session.commit()
        logger.info(
            "alert_ingested",
            extra={
                "incident_id": str(incident.id),
                "reference": incident.reference,
                "source": alert.source.value,
                "severity": severity.value,
            },
        )
        return IngestionResult(
            disposition=AlertDisposition.CREATED_INCIDENT,
            alert_id=row.id,
            incident_id=incident.id,
            incident_reference=incident.reference,
            severity=severity,
            severity_reason=reason,
            note=None,
        )

    def _attach(
        self,
        alert: NormalizedAlert,
        incident: Incident,
        severity: IncidentSeverity,
        reason: str,
        disposition: AlertDisposition,
        event_type: IncidentEventType,
        *,
        note: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> IngestionResult:
        escalated = False
        previous_severity = incident.severity
        if is_more_severe(severity, incident.severity):
            incident.severity = severity
            escalated = True

        incident.alert_count = (incident.alert_count or 0) + 1
        incident.last_alert_at = datetime.now(timezone.utc)

        self.incidents.add_event(
            incident,
            event_type=event_type,
            actor_type=ActorType.SYSTEM,
            from_status=incident.status,
            to_status=incident.status,
            message=note,
            payload={
                "alert_source": alert.source.value,
                "provider_alert_id": alert.provider_alert_id,
                "alert_severity": severity.value,
                "severity_reason": reason,
                "alert_count": incident.alert_count,
            },
        )
        if escalated:
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.SEVERITY_ESCALATED,
                actor_type=ActorType.SYSTEM,
                message=f"Severity raised from {previous_severity.value} to {severity.value} by a new alert.",
                payload={"from": previous_severity.value, "to": severity.value},
            )

        row = self.alerts.create(
            source=alert.source,
            provider_alert_id=alert.provider_alert_id,
            fingerprint=alert.fingerprint,
            title=alert.title,
            description=alert.description,
            severity_hint=alert.severity_hint,
            service_ref=alert.service_ref,
            observed_at=alert.observed_at,
            disposition=disposition,
            incident_id=incident.id,
            raw_payload=alert.raw,
        )
        self.audit.record(
            action="alert.ingested",
            actor_type="system",
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            ip_address=ip_address,
            user_agent=user_agent,
            context={
                "source": alert.source.value,
                "disposition": disposition.value,
                "severity_escalated": escalated,
                "reference": incident.reference,
            },
        )
        self.session.commit()
        logger.info(
            "alert_attached",
            extra={
                "incident_id": str(incident.id),
                "reference": incident.reference,
                "disposition": disposition.value,
                "escalated": escalated,
            },
        )
        return IngestionResult(
            disposition=disposition,
            alert_id=row.id,
            incident_id=incident.id,
            incident_reference=incident.reference,
            severity=incident.severity,
            severity_reason=reason,
            note=note + (" Severity escalated." if escalated else ""),
        )

    @staticmethod
    def _recovery_id(source: AlertSource, payload: object) -> str:
        import hashlib
        import json

        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:32]
        return f"recovery-{source.value}-{digest}"


def default_severity() -> IncidentSeverity:
    return DEFAULT_SEVERITY


def reject_unsupported_source(source: str) -> ValidationError:
    return ValidationError(f"Unsupported alert source: {source}")
