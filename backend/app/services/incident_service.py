"""Incident creation and lifecycle transitions.

Every status change writes three things in one transaction: the incident row, an
append-only incident_event, and an audit row. If any of them fails, none lands.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.core.exceptions import NotFoundError, ValidationError
from app.models.enums import (
    ActorType,
    IncidentEventType,
    IncidentSeverity,
    IncidentSource,
    IncidentStatus,
)
from app.models.incident import Incident
from app.models.user import User
from app.repositories.audit_repository import AuditRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.service_repository import ServiceRepository
from app.services.incident_state_machine import allowed_transitions, assert_transition

logger = logging.getLogger(__name__)


class IncidentService:
    def __init__(self, session: Session, organization_id: uuid.UUID) -> None:
        if organization_id is None:
            raise ValueError("IncidentService requires an organization_id")
        self.session = session
        self.organization_id = organization_id
        self.incidents = IncidentRepository(session, organization_id)
        self.services = ServiceRepository(session, organization_id)
        self.audit = AuditRepository(session, organization_id)

    # -- create -------------------------------------------------------
    def create(
        self,
        *,
        actor: User,
        title: str,
        severity: IncidentSeverity,
        source: IncidentSource,
        description: str | None = None,
        service_id: uuid.UUID | None = None,
        detected_at: datetime | None = None,
        labels: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Incident:
        if service_id is not None:
            # Raises NotFoundError for a service in another tenant.
            self.services.get_or_raise(service_id, resource="Service")
        incident = self.incidents.create(
            title=title,
            severity=severity,
            status=IncidentStatus.DETECTED,
            source=source,
            description=description,
            service_id=service_id,
            detected_at=detected_at,
            created_by_user_id=actor.id,
            labels=labels,
        )
        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.CREATED,
            actor_type=ActorType.USER,
            actor_user_id=actor.id,
            to_status=IncidentStatus.DETECTED,
            message=f"Incident reported via {source.value}.",
            payload={"severity": severity.value, "source": source.value},
        )
        self.audit.record(
            action="incident.created",
            actor_user_id=actor.id,
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            ip_address=ip_address,
            user_agent=user_agent,
            context={"reference": incident.reference, "severity": severity.value},
        )
        self.session.commit()
        self.session.refresh(incident)
        logger.info(
            "incident_created",
            extra={"incident_id": str(incident.id), "reference": incident.reference},
        )
        return incident

    # -- transition ---------------------------------------------------
    def transition(
        self,
        *,
        actor: User,
        incident_id: uuid.UUID,
        to_status: IncidentStatus,
        message: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Incident:
        incident = self.incidents.get_or_raise(incident_id, resource="Incident")
        from_status = incident.status
        assert_transition(from_status, to_status)

        if to_status == IncidentStatus.RESOLVED and from_status == IncidentStatus.DETECTED:
            # Guarded by the state machine already; kept as a named check because
            # "resolved without verification" is the failure this product exists
            # to prevent.
            raise ValidationError("An incident cannot be resolved before verification.")

        now = datetime.now(timezone.utc)
        incident.status = to_status
        if from_status == IncidentStatus.DETECTED and incident.acknowledged_at is None:
            incident.acknowledged_at = now
        if to_status == IncidentStatus.RESOLVED:
            incident.resolved_at = now
        if to_status == IncidentStatus.REOPENED:
            incident.resolved_at = None

        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.STATUS_CHANGED,
            actor_type=ActorType.USER,
            actor_user_id=actor.id,
            from_status=from_status,
            to_status=to_status,
            message=message,
        )
        self.audit.record(
            action="incident.status_changed",
            actor_user_id=actor.id,
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            ip_address=ip_address,
            user_agent=user_agent,
            context={"from": from_status.value, "to": to_status.value},
        )
        self.session.commit()
        self.session.refresh(incident)
        logger.info(
            "incident_status_changed",
            extra={
                "incident_id": str(incident.id),
                "from_status": from_status.value,
                "to_status": to_status.value,
            },
        )
        return incident

    # -- read ---------------------------------------------------------
    def detail(self, incident_id: uuid.UUID) -> tuple[Incident, list]:
        incident = self.incidents.get_or_raise(incident_id, resource="Incident")
        return incident, self.incidents.events_for(incident.id)

    def transitions_for(self, incident: Incident) -> list[IncidentStatus]:
        return allowed_transitions(incident.status)

    def add_note(self, *, actor: User, incident_id: uuid.UUID, message: str) -> Incident:
        incident = self.incidents.get_or_raise(incident_id, resource="Incident")
        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.NOTE_ADDED,
            actor_type=ActorType.USER,
            actor_user_id=actor.id,
            message=message,
        )
        self.session.commit()
        self.session.refresh(incident)
        return incident
