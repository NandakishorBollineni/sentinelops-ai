"""Phase 4: the agent graph, its typed contracts and its honesty properties."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from tests.conftest import auth, create_incident, register

from app.agents.contracts import (
    CausationStatus,
    CorrelationFinding,
    DeploymentAnalysis,
    Hypothesis,
)
from app.agents.model import DeterministicModel
from app.integrations.infrastructure.mock import MockInfrastructureProvider
from app.orchestration.graph import run_investigation

ONSET = datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc)


def _finding() -> CorrelationFinding:
    return CorrelationFinding(
        deployment_id="dep-1",
        version="1.9.2",
        deployed_at=ONSET,
        incident_onset=ONSET,
        delta_minutes=0.0,
        causation_status=CausationStatus.CORRELATED_IN_TIME,
        note="deployed 0 minutes before onset. Proximity in time is not proof of cause.",
        evidence_id="deployment-abc123",
    )


# --- the type-level boundary -----------------------------------------
def test_a_deployment_correlation_cannot_become_a_hypothesis():
    with pytest.raises(TypeError, match="cannot become a root cause"):
        _finding().to_hypothesis()


def test_a_correlation_finding_does_not_validate_as_a_hypothesis():
    with pytest.raises(ValidationError):
        Hypothesis.model_validate(_finding().model_dump())


def test_deployment_agent_output_has_no_hypothesis_field():
    assert "hypotheses" not in DeploymentAnalysis.model_fields
    assert set(DeploymentAnalysis.model_fields) == {"agent", "findings", "evidence"}


def test_a_hypothesis_requires_supporting_evidence():
    with pytest.raises(ValidationError):
        Hypothesis(statement="cpu was high", confidence=0.9, supporting_evidence_ids=[], scoring_note="x")


# --- the graph --------------------------------------------------------
def _run(service_ref: str | None = "i-checkout-01", max_steps: int = 12):
    return run_investigation(
        incident_id="incident-1",
        organization_id="org-1",
        title="High CPU on checkout-api",
        severity="sev2",
        service_ref=service_ref,
        service_name="checkout-api" if service_ref else None,
        onset=ONSET,
        provider=MockInfrastructureProvider(),
        model=DeterministicModel(),
        max_steps=max_steps,
    )


def test_graph_runs_every_agent_and_produces_a_grounded_hypothesis():
    report = _run()
    assert [step.node for step in report.steps] == [
        "triage", "log_analysis", "metrics_analysis", "deployment_analysis",
        "dependency_analysis", "root_cause", "remediation_planning", "verification", "reporting",
    ]
    assert len(report.evidence) >= 5
    assert report.hypotheses
    top = report.top_hypothesis
    assert top is not None
    known = {item.id for item in report.evidence}
    assert set(top.supporting_evidence_ids) <= known, "every claim must cite evidence we collected"
    assert 0.0 <= top.confidence <= 1.0
    assert top.scoring_note.startswith("0.45*coverage")


def test_investigation_is_deterministic():
    first, second = _run(), _run()
    assert [h.statement for h in first.hypotheses] == [h.statement for h in second.hypotheses]
    assert [h.confidence for h in first.hypotheses] == [h.confidence for h in second.hypotheses]


def test_verification_refuses_to_claim_recovery_without_an_action():
    report = _run()
    assert report.verification is not None
    assert report.verification.recovered is False
    assert "NOT confirmed" in report.verification.note
    assert report.terminal_reason == "awaiting_execution"


def test_no_service_reference_means_no_root_cause():
    report = _run(service_ref=None)
    assert report.hypotheses == []
    assert report.terminal_reason == "insufficient_evidence"
    assert any("no service reference" in item for item in report.missing_evidence)


def test_step_budget_stops_the_run():
    report = _run(max_steps=2)
    assert report.terminal_reason == "budget_exhausted"
    # The graph stops starting new work: it does not walk all nine nodes.
    assert len(report.steps) <= 4
    assert "reporting" in [step.node for step in report.steps]


def test_evidence_carries_its_source_and_is_labelled_synthetic():
    report = _run()
    assert report.synthetic_data is True
    for item in report.evidence:
        assert item.source
        assert item.synthetic is True
        assert item.window


# --- through the API --------------------------------------------------
def test_investigate_endpoint_advances_the_incident_and_records_the_report(client):
    token = register(client)["access_token"]
    service = client.post(
        "/api/v1/services",
        json={"name": "checkout-api", "provider_ref": "i-checkout-01", "tier": "critical"},
        headers=auth(token),
    ).json()
    incident = create_incident(
        client, token, title="High CPU on checkout-api", severity="sev2", service_id=service["id"]
    )

    response = client.post(f"/api/v1/incidents/{incident['id']}/investigate", headers=auth(token))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["hypotheses"]
    assert report["terminal_reason"] == "awaiting_execution"

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert detail["status"] == "remediation_proposed"
    statuses = [event["to_status"] for event in detail["events"] if event["event_type"] == "incident.status_changed"]
    assert statuses == ["triaging", "investigating", "root_cause_identified", "remediation_proposed"]
    assert detail["events"][-1]["actor_type"] == "agent"

    logs = client.get("/api/v1/audit-logs?action=incident.investigated", headers=auth(token)).json()
    assert logs["total"] == 1


def test_viewer_cannot_run_an_investigation(client, session):
    import uuid

    from tests.conftest import PASSWORD, add_member

    from app.models.enums import OrgRole

    owner = register(client, email="owner4@example.com", org="Graph Org")
    register(client, email="viewer4@example.com", org="Viewer Own")
    add_member(session, organization_id=uuid.UUID(owner["organization_id"]),
               email="viewer4@example.com", role=OrgRole.VIEWER)
    login = client.post("/api/v1/auth/login", json={"email": "viewer4@example.com", "password": PASSWORD}).json()
    switched = client.post("/api/v1/auth/organization",
                           json={"organization_id": owner["organization_id"]},
                           headers=auth(login["access_token"])).json()
    incident = create_incident(client, owner["access_token"])
    response = client.post(f"/api/v1/incidents/{incident['id']}/investigate",
                           headers=auth(switched["access_token"]))
    assert response.status_code == 403
