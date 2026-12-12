"""Incident creation and lifecycle transitions.

Every status change writes three things in one transaction: the incident row, an
append-only incident_event, and an audit row. If any of them fails, none lands.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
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
from app.models.approval import ApprovalRequest, ExecutionLog
from app.models.incident import Incident, IncidentEvent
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
    def verification(self, incident_id: uuid.UUID) -> dict:
        """Read remediation and its verification back out of the stored records.

        The workspace used to render the investigation report's placeholder note
        here, which kept saying no action had run long after one had. Everything
        below comes from a row: the executed approval, its execution log, and the
        criteria the verifier appended to the timeline.
        """
        executed = (
            self.session.execute(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.organization_id == self.organization_id,
                    ApprovalRequest.incident_id == incident_id,
                    ApprovalRequest.executed_at.is_not(None),
                )
                .order_by(ApprovalRequest.executed_at.desc())
            )
            .scalars()
            .first()
        )
        log = None
        if executed is not None:
            log = (
                self.session.execute(
                    select(ExecutionLog)
                    .where(ExecutionLog.approval_id == executed.id)
                    .order_by(ExecutionLog.created_at.desc())
                )
                .scalars()
                .first()
            )

        events = (
            self.session.execute(
                select(IncidentEvent)
                .where(
                    IncidentEvent.organization_id == self.organization_id,
                    IncidentEvent.incident_id == incident_id,
                )
                .order_by(IncidentEvent.created_at.desc())
            )
            .scalars()
            .all()
        )
        verdict = next(
            (
                event
                for event in events
                if isinstance(event.payload, dict) and event.payload.get("criteria")
            ),
            None,
        )
        criteria = list(verdict.payload["criteria"]) if verdict is not None else []
        recovered = bool(verdict is not None and verdict.to_status is IncidentStatus.RESOLVED)

        if executed is None:
            note = (
                "No remediation has executed for this incident yet, so there is nothing "
                "to verify. Approve and execute an action and the criteria will appear here."
            )
        elif recovered:
            note = (
                f"Recovery confirmed: every criterion passed on telemetry re-queried after "
                f"{executed.action} on {executed.target}."
            )
        else:
            note = (
                "Recovery NOT confirmed: at least one criterion failed on re-queried "
                "telemetry, so the incident went back to investigation."
            )

        return {
            "executed": executed is not None,
            "recovered": recovered,
            "action": executed.action if executed is not None else None,
            "target": executed.target if executed is not None else None,
            "provider": log.provider if log is not None else None,
            "executed_at": executed.executed_at if executed is not None else None,
            "verified_at": verdict.created_at if verdict is not None else None,
            "criteria": criteria,
            "note": note,
        }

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
