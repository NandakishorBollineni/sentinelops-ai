"""Tenant isolation.

These are the tests that matter most: a bug here is a data breach, not a broken
feature. Each one asserts a 404 (not 403) so the API does not confirm that an id
exists in another organization.
"""

from __future__ import annotations

import uuid

import pytest

from tests.conftest import auth, create_incident, register

from app.repositories.incident_repository import IncidentRepository
from app.repositories.service_repository import ServiceRepository


def _two_orgs(client):
    a = register(client, email="alice@example.com", org="Alpha Corp")
    b = register(client, email="bob@example.com", org="Beta Corp")
    return a, b


def test_incident_lists_are_isolated(client):
    a, b = _two_orgs(client)
    create_incident(client, a["access_token"], title="Alpha outage")

    alpha = client.get("/api/v1/incidents", headers=auth(a["access_token"])).json()
    beta = client.get("/api/v1/incidents", headers=auth(b["access_token"])).json()

    assert alpha["total"] == 1
    assert beta["total"] == 0
    assert beta["items"] == []


def test_reading_another_orgs_incident_is_404(client):
    a, b = _two_orgs(client)
    incident = create_incident(client, a["access_token"])

    response = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(b["access_token"]))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_transitioning_another_orgs_incident_is_404(client):
    a, b = _two_orgs(client)
    incident = create_incident(client, a["access_token"])

    response = client.post(
        f"/api/v1/incidents/{incident['id']}/transitions",
        json={"to_status": "triaging"},
        headers=auth(b["access_token"]),
    )
    assert response.status_code == 404

    # And the owner's incident is untouched.
    check = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(a["access_token"])).json()
    assert check["status"] == "detected"


def test_cannot_attach_a_service_from_another_org(client):
    a, b = _two_orgs(client)
    service = client.post(
        "/api/v1/services",
        json={"name": "checkout-api", "tier": "critical"},
        headers=auth(a["access_token"]),
    ).json()

    response = client.post(
        "/api/v1/incidents",
        json={"title": "Cross tenant service", "severity": "sev2", "service_id": service["id"]},
        headers=auth(b["access_token"]),
    )
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Service not found."


def test_service_lists_are_isolated(client):
    a, b = _two_orgs(client)
    client.post("/api/v1/services", json={"name": "alpha-api"}, headers=auth(a["access_token"]))

    beta = client.get("/api/v1/services", headers=auth(b["access_token"])).json()
    assert beta["total"] == 0


def test_audit_logs_are_isolated(client):
    a, b = _two_orgs(client)
    incident_id = create_incident(client, a["access_token"])["id"]

    alpha = client.get("/api/v1/audit-logs", headers=auth(a["access_token"])).json()
    beta = client.get("/api/v1/audit-logs", headers=auth(b["access_token"])).json()

    assert "incident.created" in {row["action"] for row in alpha["items"]}
    # Beta's own registration is audited (correctly, in beta), but nothing from
    # alpha's incident may appear.
    beta_actions = {row["action"] for row in beta["items"]}
    assert "incident.created" not in beta_actions
    assert all(row["resource_id"] != incident_id for row in beta["items"])


def test_status_counts_are_isolated(client):
    a, b = _two_orgs(client)
    create_incident(client, a["access_token"])
    create_incident(client, a["access_token"], title="Second")

    alpha = client.get("/api/v1/incidents/stats/status-counts", headers=auth(a["access_token"])).json()
    beta = client.get("/api/v1/incidents/stats/status-counts", headers=auth(b["access_token"])).json()
    assert alpha["total"] == 2
    assert beta["total"] == 0


def test_repository_refuses_to_run_without_an_organization(session):
    with pytest.raises(ValueError, match="requires an organization_id"):
        IncidentRepository(session, None)
    with pytest.raises(ValueError, match="requires an organization_id"):
        ServiceRepository(session, None)


def test_repository_refuses_an_entity_from_another_org(session):
    from app.models.enums import IncidentSeverity, IncidentSource, IncidentStatus
    from app.models.incident import Incident

    foreign = Incident(
        organization_id=uuid.uuid4(),
        sequence_number=1,
        reference="INC-000001",
        title="Foreign",
        severity=IncidentSeverity.SEV3,
        status=IncidentStatus.DETECTED,
        source=IncidentSource.MANUAL,
    )
    repo = IncidentRepository(session, uuid.uuid4())
    with pytest.raises(ValueError, match="does not match repository scope"):
        repo.add(foreign)
