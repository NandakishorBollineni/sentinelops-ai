"""Run an investigation for an incident and record it.

The graph produces a report; this service decides which lifecycle transitions are
legal, writes them with the report attached as the event payload, and audits the
run. An agent cannot move an incident by itself.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.contracts import InvestigationReport
from app.agents.model import DeterministicModel, ModelProvider
from app.core.context import get_request_id
from app.core.exceptions import ConflictError
from app.integrations.infrastructure.base import InfrastructureProvider
from app.integrations.infrastructure.factory import get_infrastructure_provider
from app.models.enums import (
    ActorType,
    IncidentEventType,
    IncidentStatus,
)
from app.orchestration.graph import run_investigation
from app.repositories.audit_repository import AuditRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.service_repository import ServiceRepository
from app.services.incident_state_machine import can_transition
from app.services.knowledge_service import KnowledgeService

logger = logging.getLogger(__name__)

#: The canonical investigation path. The service walks it from wherever the
#: incident currently is, and stops if a step is not legal.
INVESTIGATION_PATH = [
    IncidentStatus.TRIAGING,
    IncidentStatus.INVESTIGATING,
    IncidentStatus.ROOT_CAUSE_IDENTIFIED,
    IncidentStatus.REMEDIATION_PROPOSED,
]

SUCCESSFUL_TERMINAL = {"awaiting_execution", None}


class InvestigationService:
    def __init__(
        self,
        session: Session,
        organization_id: uuid.UUID,
        *,
        provider: InfrastructureProvider | None = None,
        model: ModelProvider | None = None,
    ) -> None:
        if organization_id is None:
            raise ValueError("InvestigationService requires an organization_id")
        self.session = session
        self.organization_id = organization_id
        self.incidents = IncidentRepository(session, organization_id)
        self.services = ServiceRepository(session, organization_id)
        self.audit = AuditRepository(session, organization_id)
        self.provider = provider or get_infrastructure_provider()
        self.model = model or DeterministicModel()

    def investigate(self, incident_id: uuid.UUID, *, actor_id: uuid.UUID | None = None) -> tuple[object, InvestigationReport]:
        incident = self.incidents.get_or_raise(incident_id, resource="Incident")
        service = self.services.get(incident.service_id) if incident.service_id else None

        report = run_investigation(
            incident_id=str(incident.id),
            organization_id=str(self.organization_id),
            title=incident.title,
            severity=incident.severity.value,
            service_ref=service.provider_ref if service else None,
            service_name=service.name if service else None,
            onset=incident.detected_at or datetime.now(timezone.utc),
            provider=self.provider,
            model=self.model,
            knowledge=KnowledgeService(self.session, self.organization_id),
        )

        self._apply_transitions(incident, report, actor_id)
        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.NOTE_ADDED,
            actor_type=ActorType.AGENT,
            actor_user_id=None,
            message=(
                f"Investigation complete: {len(report.evidence)} evidence items, "
                f"{len(report.hypotheses)} hypotheses, top confidence "
                f"{report.top_hypothesis.confidence if report.top_hypothesis else 0:.2f}. "
                f"Terminal reason: {report.terminal_reason or 'none'}."
            ),
            payload=report.model_dump(mode="json"),
        )
        self.audit.record(
            action="incident.investigated",
            actor_user_id=actor_id,
            actor_type="agent",
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            context={
                "evidence": len(report.evidence),
                "hypotheses": len(report.hypotheses),
                "terminal_reason": report.terminal_reason,
                "model_calls": report.model_calls,
                "synthetic": report.synthetic_data,
            },
        )
        self.session.commit()
        self.session.refresh(incident)
        logger.info(
            "investigation_completed",
            extra={
                "incident_id": str(incident.id),
                "evidence": len(report.evidence),
                "terminal_reason": report.terminal_reason,
            },
        )
        return incident, report

    def _apply_transitions(self, incident, report: InvestigationReport, actor_id: uuid.UUID | None) -> None:
        target_index = len(INVESTIGATION_PATH)
        if report.terminal_reason == "insufficient_evidence":
            # Stop before claiming a root cause: go as far as investigating only.
            target_index = INVESTIGATION_PATH.index(IncidentStatus.INVESTIGATING) + 1

        for status in INVESTIGATION_PATH[:target_index]:
            if not can_transition(incident.status, status):
                if incident.status is status:
                    continue
                raise ConflictError(
                    f"Investigation cannot move this incident from {incident.status.value} to {status.value}.",
                    details={"status": incident.status.value, "blocked_at": status.value},
                )
            previous = incident.status
            incident.status = status
            if status is IncidentStatus.REMEDIATION_PROPOSED and report.remediation:
                incident.labels = {
                    **(incident.labels or {}),
                    "remediation_highest_risk": report.remediation.highest_risk.value,
                    "remediation_requires_approval": report.remediation.requires_approval,
                }
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.STATUS_CHANGED,
                actor_type=ActorType.AGENT,
                actor_user_id=None,
                from_status=previous,
                to_status=status,
                message=f"Agent investigation advanced the incident to {status.value}.",
                payload={"actor": "investigation_graph"},
            )
