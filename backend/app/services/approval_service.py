"""Approval engine and sandbox execution.

The rules that matter:

* Nothing above LOW risk executes without an approval row in `approved` state.
* An approval expires; an expired one can never be executed.
* One approval authorises exactly one execution (`idempotency_key` is unique).
* Verification re-reads telemetry after the action and only then may the incident
  reach `resolved`. A failed verification sends the incident back to
  investigation, never to resolved.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.integrations.infrastructure.base import InfrastructureProvider, MetricName
from app.integrations.infrastructure.factory import get_infrastructure_provider
from app.integrations.infrastructure.mock import MockInfrastructureProvider
from app.models.approval import ApprovalRequest, ExecutionLog
from app.models.enums import (
    ActorType,
    ApprovalStatus,
    IncidentEventType,
    IncidentStatus,
    OrgRole,
    RiskClass,
)
from app.repositories.audit_repository import AuditRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.service_repository import ServiceRepository
from app.security.rbac import require_role

logger = logging.getLogger(__name__)

EXPIRY_MINUTES = {RiskClass.LOW: 60, RiskClass.MEDIUM: 30, RiskClass.HIGH: 15, RiskClass.CRITICAL: 10}
APPROVER_ROLE = {
    RiskClass.LOW: OrgRole.RESPONDER,
    RiskClass.MEDIUM: OrgRole.RESPONDER,
    RiskClass.HIGH: OrgRole.ADMIN,
    RiskClass.CRITICAL: OrgRole.OWNER,
}
VERIFICATION_METRICS = (
    MetricName.CPU_UTILIZATION,
    MetricName.MEMORY_UTILIZATION,
    MetricName.DISK_UTILIZATION,
    MetricName.LATENCY_P99_MS,
    MetricName.ERROR_RATE,
)
TOLERANCE_PERCENT = 25.0
#: A relative tolerance is meaningless on a metric that sits near zero: an error
#: rate wobbling 0.17 -> 0.41 is 142% of the start value and completely healthy.
#: Each unit therefore gets an absolute floor, and a real regression (0.4 -> 26)
#: still fails because it clears the floor by orders of magnitude.
TOLERANCE_FLOOR = {"percent": 0.5, "milliseconds": 10.0, "bytes_per_second": 1000.0}


class ApprovalService:
    def __init__(
        self,
        session: Session,
        organization_id: uuid.UUID,
        *,
        provider: InfrastructureProvider | None = None,
    ) -> None:
        if organization_id is None:
            raise ValueError("ApprovalService requires an organization_id")
        self.session = session
        self.organization_id = organization_id
        self.incidents = IncidentRepository(session, organization_id)
        self.services = ServiceRepository(session, organization_id)
        self.audit = AuditRepository(session, organization_id)
        self.provider = provider or get_infrastructure_provider()

    # -- helpers ------------------------------------------------------
    def _get(self, approval_id: uuid.UUID) -> ApprovalRequest:
        stmt = select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == self.organization_id,
        )
        approval = self.session.execute(stmt).scalar_one_or_none()
        if approval is None:
            raise NotFoundError("Approval request not found.", details={"id": str(approval_id)})
        return approval

    @staticmethod
    def _expire_if_needed(approval: ApprovalRequest) -> ApprovalRequest:
        now = datetime.now(timezone.utc)
        # An approval that expires after being approved must still expire: the
        # window is the window, whichever side of the decision it lands on.
        if approval.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED) and approval.expires_at <= now:
            approval.status = ApprovalStatus.EXPIRED
        return approval

    def _plan_from_incident(self, incident) -> dict:
        """The most recent investigation report attached to the incident."""
        for event in reversed(self.incidents.events_for(incident.id)):
            payload = event.payload or {}
            if payload.get("remediation"):
                return payload
        raise ConflictError(
            "There is no investigation report with a remediation plan on this incident yet.",
            details={"incident_id": str(incident.id)},
        )

    # -- create -------------------------------------------------------
    def request_approvals(self, incident_id: uuid.UUID, *, actor_id: uuid.UUID | None = None) -> list[ApprovalRequest]:
        incident = self.incidents.get_or_raise(incident_id, resource="Incident")
        report = self._plan_from_incident(incident)
        plan = report["remediation"]

        created: list[ApprovalRequest] = []
        for step in plan["steps"]:
            risk = RiskClass(step["risk_class"])
            if risk is RiskClass.LOW:
                continue  # read-only diagnostics never need a human
            approval = ApprovalRequest(
                organization_id=self.organization_id,
                incident_id=incident.id,
                action=step["action"],
                target=step["target"],
                risk_class=risk,
                rationale=step.get("rationale"),
                rollback_plan=(
                    "Revert the change and re-check the same metrics; the action is reversible."
                    if step.get("reversible")
                    else "Not reversible: requires a follow-up change or restore from backup."
                ),
                action_payload={"step": step, "plan_evidence": plan.get("based_on_evidence_ids", [])},
                status=ApprovalStatus.PENDING,
                requested_by="agent",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=EXPIRY_MINUTES[risk]),
                idempotency_key=uuid.uuid4().hex,
            )
            self.session.add(approval)
            created.append(approval)
        if not created:
            raise ConflictError("The plan contains only LOW risk steps; nothing needs approval.")

        self.session.flush()
        if incident.status is IncidentStatus.REMEDIATION_PROPOSED:
            previous = incident.status
            incident.status = IncidentStatus.AWAITING_APPROVAL
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.STATUS_CHANGED,
                actor_type=ActorType.AGENT,
                from_status=previous,
                to_status=IncidentStatus.AWAITING_APPROVAL,
                message=f"{len(created)} approval request(s) created; highest risk {max(a.risk_class.rank for a in created)}.",
                payload={"approval_ids": [str(a.id) for a in created]},
            )
        self.audit.record(
            action="approval.requested",
            actor_user_id=actor_id,
            actor_type="agent",
            resource_type="incident",
            resource_id=str(incident.id),
            request_id=get_request_id(),
            context={"count": len(created), "risks": [a.risk_class.value for a in created]},
        )
        self.session.commit()
        return created

    # -- decide -------------------------------------------------------
    def decide(
        self,
        approval_id: uuid.UUID,
        *,
        approve: bool,
        actor_id: uuid.UUID,
        actor_role: OrgRole | str | None,
        reason: str | None = None,
    ) -> ApprovalRequest:
        approval = self._expire_if_needed(self._get(approval_id))
        if approval.status is ApprovalStatus.EXPIRED:
            self.session.commit()
            raise ConflictError("This approval request has expired.", details={"status": "expired"})
        if approval.status is not ApprovalStatus.PENDING:
            raise ConflictError(
                f"This approval is already {approval.status.value}.",
                details={"status": approval.status.value},
            )
        require_role(actor_role, APPROVER_ROLE[approval.risk_class])

        approval.status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        approval.approver_user_id = actor_id
        approval.decided_at = datetime.now(timezone.utc)
        approval.decision_reason = reason
        self.session.flush()

        incident = self.incidents.get_or_raise(approval.incident_id, resource="Incident")
        if not approve:
            previous = incident.status
            incident.status = IncidentStatus.FAILED
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.STATUS_CHANGED,
                actor_type=ActorType.USER,
                actor_user_id=actor_id,
                from_status=previous,
                to_status=IncidentStatus.FAILED,
                message=f"Remediation rejected: {reason or 'no reason given'}",
                payload={"approval_id": str(approval.id)},
            )
        self.audit.record(
            action="approval.approved" if approve else "approval.rejected",
            actor_user_id=actor_id,
            resource_type="approval",
            resource_id=str(approval.id),
            request_id=get_request_id(),
            context={"risk": approval.risk_class.value, "action": approval.action, "reason": reason},
        )
        self.session.commit()
        return approval

    # -- execute ------------------------------------------------------
    def execute(self, approval_id: uuid.UUID, *, actor_id: uuid.UUID) -> tuple[ApprovalRequest, dict]:
        approval = self._expire_if_needed(self._get(approval_id))
        if approval.status is ApprovalStatus.EXPIRED:
            self.session.commit()
            raise ConflictError("This approval request has expired and cannot be executed.")
        if approval.status is ApprovalStatus.EXECUTED:
            raise ConflictError("This approval has already been executed.")
        if approval.status is not ApprovalStatus.APPROVED:
            raise ConflictError(
                f"Only an approved action can be executed; this one is {approval.status.value}.",
                details={"status": approval.status.value},
            )

        incident = self.incidents.get_or_raise(approval.incident_id, resource="Incident")
        service = self.services.get(incident.service_id) if incident.service_id else None
        target_ref = service.provider_ref if service and service.provider_ref else approval.target

        previous = incident.status
        incident.status = IncidentStatus.EXECUTING
        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.STATUS_CHANGED,
            actor_type=ActorType.USER,
            actor_user_id=actor_id,
            from_status=previous,
            to_status=IncidentStatus.EXECUTING,
            message=f"Executing approved action {approval.action} on {approval.target}.",
            payload={"approval_id": str(approval.id)},
        )

        result = self._call_provider(approval, target_ref)
        approval.status = ApprovalStatus.EXECUTED if result.accepted else ApprovalStatus.FAILED
        approval.executed_at = datetime.now(timezone.utc)
        approval.execution_detail = result.detail

        self.session.add(
            ExecutionLog(
                organization_id=self.organization_id,
                approval_id=approval.id,
                incident_id=incident.id,
                action=approval.action,
                target=approval.target,
                provider=self.provider.name,
                accepted=result.accepted,
                detail=result.detail,
                idempotency_key=approval.idempotency_key,
                actor_user_id=actor_id,
            )
        )
        if not result.accepted:
            incident.status = IncidentStatus.FAILED
            self.session.flush()
            self.session.commit()
            raise ConflictError("The provider rejected the action.", details={"detail": result.detail})

        if isinstance(self.provider, MockInfrastructureProvider):
            self.provider.mark_remediated(target_ref)

        verification = self.verify(incident, service_ref=target_ref, actor_id=actor_id)
        self.audit.record(
            action="approval.executed",
            actor_user_id=actor_id,
            resource_type="approval",
            resource_id=str(approval.id),
            request_id=get_request_id(),
            context={
                "action": approval.action,
                "provider": self.provider.name,
                "recovered": verification["recovered"],
            },
        )
        self.session.commit()
        self.session.refresh(approval)
        logger.info(
            "approval_executed",
            extra={"approval_id": str(approval.id), "recovered": verification["recovered"]},
        )
        return approval, verification

    def _call_provider(self, approval: ApprovalRequest, target_ref: str):
        if approval.action == "scale_service":
            return self.provider.scale_service(
                target_ref, desired_capacity=4, idempotency_key=approval.idempotency_key
            )
        if approval.action in ("restart_service", "rollback_deployment", "rotate_logs"):
            return self.provider.restart_service(target_ref, idempotency_key=approval.idempotency_key)
        raise ConflictError(
            "No provider implementation for that action.", details={"action": approval.action}
        )

    # -- verify -------------------------------------------------------
    def verify(self, incident, *, service_ref: str, actor_id: uuid.UUID | None = None) -> dict:
        incident.status = IncidentStatus.VERIFYING
        self.incidents.add_event(
            incident,
            event_type=IncidentEventType.STATUS_CHANGED,
            actor_type=ActorType.AGENT,
            from_status=IncidentStatus.EXECUTING,
            to_status=IncidentStatus.VERIFYING,
            message="Checking post-action telemetry against verification criteria.",
            payload={},
        )

        criteria: list[dict[str, object]] = []
        for metric in VERIFICATION_METRICS:
            series = self.provider.query_metrics(service_ref, metric, window_minutes=10)
            if not series.points:
                continue
            first, last = series.points[0].value, series.points[-1].value
            if first <= 0:
                continue
            delta = abs(last - first)
            floor = TOLERANCE_FLOOR.get(series.unit, 1.0)
            allowed = max(first * TOLERANCE_PERCENT / 100, floor)
            criteria.append(
                {
                    "criterion": (
                        f"{metric.value} within {TOLERANCE_PERCENT:.0f}% of the post-action baseline "
                        f"or {floor:g} {series.unit}"
                    ),
                    "observed": f"{first} -> {last} (delta {delta:.2f} {series.unit}, allowed {allowed:.2f})",
                    "passed": delta <= allowed,
                }
            )
        errors = [entry for entry in self.provider.query_logs(service_ref, window_minutes=10) if entry.level.value == "error"]
        criteria.append(
            {
                "criterion": "no error-level log entries in the verification window",
                "observed": f"{len(errors)} error entries",
                "passed": not errors,
            }
        )

        recovered = bool(criteria) and all(item["passed"] for item in criteria)
        if recovered:
            incident.status = IncidentStatus.RESOLVED
            incident.resolved_at = datetime.now(timezone.utc)
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.STATUS_CHANGED,
                actor_type=ActorType.AGENT,
                from_status=IncidentStatus.VERIFYING,
                to_status=IncidentStatus.RESOLVED,
                message="Verification passed on re-queried telemetry; incident resolved.",
                payload={"criteria": criteria},
            )
        else:
            self.incidents.add_event(
                incident,
                event_type=IncidentEventType.STATUS_CHANGED,
                actor_type=ActorType.AGENT,
                from_status=IncidentStatus.VERIFYING,
                to_status=IncidentStatus.INVESTIGATING,
                message="Verification FAILED; returning the incident to investigation. Not resolved.",
                payload={"criteria": criteria},
            )
            incident.status = IncidentStatus.INVESTIGATING
        self.session.flush()
        return {"recovered": recovered, "criteria": criteria, "provider": self.provider.name}

    # -- read ---------------------------------------------------------
    def list_approvals(self, *, status: ApprovalStatus | None = None) -> list[ApprovalRequest]:
        stmt = select(ApprovalRequest).where(ApprovalRequest.organization_id == self.organization_id)
        if status:
            stmt = stmt.where(ApprovalRequest.status == status)
        return list(self.session.execute(stmt.order_by(ApprovalRequest.created_at.desc())).scalars().all())

    def get(self, approval_id: uuid.UUID) -> ApprovalRequest:
        return self._expire_if_needed(self._get(approval_id))
