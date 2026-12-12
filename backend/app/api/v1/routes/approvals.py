"""Approval endpoints: request, decide, execute.

Role requirements come from the risk class, not the route: a responder can approve
a MEDIUM action, an admin is needed for HIGH, an owner for CRITICAL. That mapping
lives in the service so it cannot be bypassed by calling a different route.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_incident_service, require_min_role, require_org_principal
from app.db.session import get_db
from app.models.enums import ApprovalStatus, OrgRole
from app.schemas.common import ErrorResponse
from app.services.approval_service import ApprovalService

router = APIRouter(tags=["approvals"])


class ApprovalOut(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    action: str
    target: str
    risk_class: str
    status: str
    rationale: str | None
    rollback_plan: str | None
    requested_by: str
    approver_user_id: uuid.UUID | None
    decision_reason: str | None
    decided_at: datetime | None
    expires_at: datetime
    executed_at: datetime | None
    execution_detail: str | None
    created_at: datetime

    @classmethod
    def of(cls, approval) -> "ApprovalOut":  # type: ignore[no-untyped-def]
        return cls(
            id=approval.id,
            incident_id=approval.incident_id,
            action=approval.action,
            target=approval.target,
            risk_class=approval.risk_class.value,
            status=approval.status.value,
            rationale=approval.rationale,
            rollback_plan=approval.rollback_plan,
            requested_by=approval.requested_by,
            approver_user_id=approval.approver_user_id,
            decision_reason=approval.decision_reason,
            decided_at=approval.decided_at,
            expires_at=approval.expires_at,
            executed_at=approval.executed_at,
            execution_detail=approval.execution_detail,
            created_at=approval.created_at,
        )


class DecisionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class ExecutionResponse(BaseModel):
    approval: ApprovalOut
    recovered: bool
    criteria: list[dict[str, Any]]
    provider: str


def _service(principal: Principal, session: Session) -> ApprovalService:
    return ApprovalService(session, principal.organization_id)


@router.post(
    "/incidents/{incident_id}/approvals",
    response_model=list[ApprovalOut],
    summary="Create approval requests from the investigation's remediation plan (responder+)",
    responses={409: {"model": ErrorResponse}},
)
def request_approvals(
    incident_id: uuid.UUID,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    session: Session = Depends(get_db),
) -> list[ApprovalOut]:
    created = _service(principal, session).request_approvals(incident_id, actor_id=principal.user_id)
    return [ApprovalOut.of(item) for item in created]


@router.get("/approvals", response_model=list[ApprovalOut], summary="Approval queue")
def list_approvals(
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> list[ApprovalOut]:
    return [ApprovalOut.of(item) for item in _service(principal, session).list_approvals(status=status_filter)]


@router.get("/approvals/{approval_id}", response_model=ApprovalOut, summary="One approval request")
def get_approval(
    approval_id: uuid.UUID,
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> ApprovalOut:
    return ApprovalOut.of(_service(principal, session).get(approval_id))


@router.post(
    "/approvals/{approval_id}/approve",
    response_model=ApprovalOut,
    summary="Approve (role depends on risk class)",
    responses={403: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def approve(
    approval_id: uuid.UUID,
    payload: DecisionRequest,
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> ApprovalOut:
    approval = _service(principal, session).decide(
        approval_id, approve=True, actor_id=principal.user_id, actor_role=principal.role, reason=payload.reason
    )
    return ApprovalOut.of(approval)


@router.post(
    "/approvals/{approval_id}/reject",
    response_model=ApprovalOut,
    summary="Reject (same role requirement as approving)",
)
def reject(
    approval_id: uuid.UUID,
    payload: DecisionRequest,
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> ApprovalOut:
    approval = _service(principal, session).decide(
        approval_id, approve=False, actor_id=principal.user_id, actor_role=principal.role, reason=payload.reason
    )
    return ApprovalOut.of(approval)


@router.post(
    "/approvals/{approval_id}/execute",
    response_model=ExecutionResponse,
    summary="Execute an approved action, then verify and resolve (responder+)",
    responses={409: {"model": ErrorResponse}},
)
def execute(
    approval_id: uuid.UUID,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    session: Session = Depends(get_db),
) -> ExecutionResponse:
    approval, verification = _service(principal, session).execute(approval_id, actor_id=principal.user_id)
    return ExecutionResponse(
        approval=ApprovalOut.of(approval),
        recovered=bool(verification["recovered"]),
        criteria=verification["criteria"],
        provider=str(verification["provider"]),
    )
