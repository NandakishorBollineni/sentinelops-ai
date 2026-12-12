"""Phase 6: approval engine, sandbox execution and verification."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import PASSWORD, add_member, auth, create_incident, register

from app.models.enums import ApprovalStatus, IncidentStatus, OrgRole, RiskClass
from app.models.approval import ApprovalRequest


def _prepared(client):
    """An organization with a service, an investigated incident and a pending approval."""
    body = register(client, org="Approval Org")
    token = body["access_token"]
    service = client.post(
        "/api/v1/services",
        json={"name": "checkout-api", "provider_ref": "i-checkout-01", "tier": "critical"},
        headers=auth(token),
    ).json()
    incident = create_incident(
        client, token, title="High CPU checkout-api", severity="sev2", service_id=service["id"]
    )
    investigated = client.post(f"/api/v1/incidents/{incident['id']}/investigate", headers=auth(token))
    assert investigated.status_code == 200, investigated.text
    approvals = client.post(f"/api/v1/incidents/{incident['id']}/approvals", headers=auth(token))
    assert approvals.status_code == 200, approvals.text
    return token, incident, approvals.json()


def test_full_loop_resolves_only_after_verification(client):
    token, incident, approvals = _prepared(client)
    approval = approvals[0]
    assert approval["status"] == "pending"
    assert approval["risk_class"] in ("medium", "high")
    assert approval["rollback_plan"]

    queued = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert queued["status"] == "awaiting_approval"

    approved = client.post(
        f"/api/v1/approvals/{approval['id']}/approve", json={"reason": "low blast radius"},
        headers=auth(token),
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approver_user_id"]

    executed = client.post(f"/api/v1/approvals/{approval['id']}/execute", headers=auth(token))
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["recovered"] is True
    assert body["criteria"] and all(item["passed"] for item in body["criteria"])
    assert body["provider"] == "mock"

    final = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert final["status"] == "resolved"
    assert final["resolved_at"] is not None
    transitions = [e["to_status"] for e in final["events"] if e["event_type"] == "incident.status_changed"]
    assert transitions[-3:] == ["executing", "verifying", "resolved"]


def test_execution_requires_an_approval(client):
    token, _incident, approvals = _prepared(client)
    response = client.post(f"/api/v1/approvals/{approvals[0]['id']}/execute", headers=auth(token))
    assert response.status_code == 409
    assert "approved action" in response.json()["error"]["message"]


def test_one_approval_authorises_exactly_one_execution(client):
    token, _incident, approvals = _prepared(client)
    approval_id = approvals[0]["id"]
    client.post(f"/api/v1/approvals/{approval_id}/approve", json={}, headers=auth(token))
    assert client.post(f"/api/v1/approvals/{approval_id}/execute", headers=auth(token)).status_code == 200
    again = client.post(f"/api/v1/approvals/{approval_id}/execute", headers=auth(token))
    assert again.status_code == 409
    assert "already been executed" in again.json()["error"]["message"]


def test_expired_approval_cannot_be_executed(client, session):
    token, _incident, approvals = _prepared(client)
    approval_id = approvals[0]["id"]
    client.post(f"/api/v1/approvals/{approval_id}/approve", json={}, headers=auth(token))

    row = session.get(ApprovalRequest, uuid.UUID(approval_id))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    session.commit()

    response = client.post(f"/api/v1/approvals/{approval_id}/execute", headers=auth(token))
    assert response.status_code == 409
    assert "expired" in response.json()["error"]["message"]


def test_rejection_fails_the_incident_and_blocks_execution(client):
    token, incident, approvals = _prepared(client)
    approval_id = approvals[0]["id"]
    rejected = client.post(
        f"/api/v1/approvals/{approval_id}/reject", json={"reason": "not now"}, headers=auth(token)
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    final = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert final["status"] == "failed"

    blocked = client.post(f"/api/v1/approvals/{approval_id}/execute", headers=auth(token))
    assert blocked.status_code == 409


def test_viewer_cannot_approve(client, session):
    owner_token, _incident, approvals = _prepared(client)
    register(client, email="viewer6@example.com", org="Viewer Own 6")
    org_id = client.get("/api/v1/organizations/current", headers=auth(owner_token)).json()["id"]
    add_member(session, organization_id=uuid.UUID(org_id), email="viewer6@example.com", role=OrgRole.VIEWER)
    login = client.post("/api/v1/auth/login", json={"email": "viewer6@example.com", "password": PASSWORD}).json()
    switched = client.post("/api/v1/auth/organization", json={"organization_id": org_id},
                           headers=auth(login["access_token"])).json()
    response = client.post(f"/api/v1/approvals/{approvals[0]['id']}/approve", json={},
                           headers=auth(switched["access_token"]))
    assert response.status_code == 403


def test_high_risk_requires_an_admin(client, session):
    owner_token, incident, _approvals = _prepared(client)
    # A responder-role member, and a HIGH risk approval on the same incident.
    register(client, email="resp6@example.com", org="Responder Own 6")
    org_id = client.get("/api/v1/organizations/current", headers=auth(owner_token)).json()["id"]
    add_member(session, organization_id=uuid.UUID(org_id), email="resp6@example.com", role=OrgRole.RESPONDER)

    high = ApprovalRequest(
        organization_id=uuid.UUID(org_id),
        incident_id=uuid.UUID(incident["id"]),
        action="rollback_deployment",
        target="checkout-api -> 1.9.1",
        risk_class=RiskClass.HIGH,
        status=ApprovalStatus.PENDING,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        idempotency_key=uuid.uuid4().hex,
    )
    session.add(high)
    session.commit()

    login = client.post("/api/v1/auth/login", json={"email": "resp6@example.com", "password": PASSWORD}).json()
    switched = client.post("/api/v1/auth/organization", json={"organization_id": org_id},
                           headers=auth(login["access_token"])).json()
    denied = client.post(f"/api/v1/approvals/{high.id}/approve", json={},
                         headers=auth(switched["access_token"]))
    assert denied.status_code == 403
    assert denied.json()["error"]["details"]["required_role"] == "admin"

    allowed = client.post(f"/api/v1/approvals/{high.id}/approve", json={}, headers=auth(owner_token))
    assert allowed.status_code == 200


def test_another_org_cannot_see_or_approve(client):
    _token, _incident, approvals = _prepared(client)
    other = register(client, email="other6@example.com", org="Other Approval Org")
    assert client.get(f"/api/v1/approvals/{approvals[0]['id']}", headers=auth(other["access_token"])).status_code == 404
    assert client.post(f"/api/v1/approvals/{approvals[0]['id']}/approve", json={},
                       headers=auth(other["access_token"])).status_code == 404
    assert client.get("/api/v1/approvals", headers=auth(other["access_token"])).json() == []


def test_failed_verification_returns_the_incident_to_investigation(client, session):
    """If the post-action telemetry does not recover, the incident must NOT resolve."""
    from app.integrations.infrastructure.mock import MockInfrastructureProvider
    from app.services.approval_service import ApprovalService

    class NeverRecovers(MockInfrastructureProvider):
        def mark_remediated(self, provider_ref: str) -> None:  # noqa: D401 - deliberate no-op
            return None

    token, incident, approvals = _prepared(client)
    client.post(f"/api/v1/approvals/{approvals[0]['id']}/approve", json={}, headers=auth(token))

    org_id = uuid.UUID(client.get("/api/v1/organizations/current", headers=auth(token)).json()["id"])
    service = ApprovalService(session, org_id, provider=NeverRecovers())
    _approval, verification = service.execute(uuid.UUID(approvals[0]["id"]), actor_id=None)

    assert verification["recovered"] is False
    session.expire_all()
    from app.models.incident import Incident

    row = session.get(Incident, uuid.UUID(incident["id"]))
    assert row.status is IncidentStatus.INVESTIGATING
    assert row.resolved_at is None


def test_verification_panel_data_reflects_the_execution(client):
    """The workspace must never show a placeholder verdict over a real execution.

    This panel once read the investigation report's note, which said no action had
    executed even when one had. The incident detail now carries the verdict built
    from the executed approval, its execution log and the verifier's criteria.
    """
    token, incident, approvals = _prepared(client)

    before = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert before["verification"]["executed"] is False
    assert before["verification"]["recovered"] is False
    assert before["verification"]["criteria"] == []
    assert "nothing to verify" in before["verification"]["note"]

    approval = approvals[0]
    client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        json={"reason": "runbook match"},
        headers=auth(token),
    )
    executed = client.post(f"/api/v1/approvals/{approval['id']}/execute", headers=auth(token))
    assert executed.status_code == 200, executed.text
    returned = executed.json()["criteria"]

    after = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    verification = after["verification"]
    assert after["status"] == "resolved"
    assert verification["executed"] is True
    assert verification["recovered"] is True
    assert verification["action"] == approval["action"]
    assert verification["target"] == approval["target"]
    assert verification["provider"] == "mock"
    assert verification["executed_at"] and verification["verified_at"]
    assert verification["criteria"] == returned
    assert all(item["passed"] for item in verification["criteria"])
    assert "Recovery confirmed" in verification["note"]


def test_verification_panel_says_nothing_executed_when_nothing_did(client):
    """An approved-but-unexecuted action is still not evidence of recovery."""
    token, incident, approvals = _prepared(client)
    client.post(
        f"/api/v1/approvals/{approvals[0]['id']}/approve",
        json={"reason": "approved, not run"},
        headers=auth(token),
    )
    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert detail["status"] == "awaiting_approval"
    assert detail["verification"]["executed"] is False
    assert detail["verification"]["criteria"] == []
