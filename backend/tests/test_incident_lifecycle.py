"""Incident lifecycle: the state machine, the timeline and the audit trail."""

from __future__ import annotations

import pytest

from tests.conftest import auth, create_incident, register

FULL_PATH = [
    "triaging",
    "investigating",
    "root_cause_identified",
    "remediation_proposed",
    "awaiting_approval",
    "executing",
    "verifying",
    "resolved",
]


def test_create_incident_starts_detected_with_a_creation_event(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)

    assert incident["status"] == "detected"
    assert incident["reference"] == "INC-000001"
    assert incident["acknowledged_at"] is None
    assert incident["resolved_at"] is None

    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert [event["event_type"] for event in detail["events"]] == ["incident.created"]
    assert detail["allowed_transitions"] == ["escalated", "failed", "triaging"]


def test_full_lifecycle_to_resolved(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    url = f"/api/v1/incidents/{incident['id']}/transitions"

    for target in FULL_PATH:
        response = client.post(url, json={"to_status": target}, headers=auth(token))
        assert response.status_code == 200, (target, response.text)
        assert response.json()["status"] == target

    final = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()
    assert final["resolved_at"] is not None
    assert final["acknowledged_at"] is not None
    statuses = [event["to_status"] for event in final["events"] if event["event_type"] == "incident.status_changed"]
    assert statuses == FULL_PATH
    assert len(final["events"]) == 1 + len(FULL_PATH)


def test_cannot_skip_verification_to_resolved(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    response = client.post(
        f"/api/v1/incidents/{incident['id']}/transitions",
        json={"to_status": "resolved"},
        headers=auth(token),
    )
    assert response.status_code == 409
    body = response.json()["error"]
    assert body["code"] == "invalid_transition"
    assert "triaging" in body["details"]["allowed"]


def test_transition_to_same_status_is_rejected(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    response = client.post(
        f"/api/v1/incidents/{incident['id']}/transitions",
        json={"to_status": "detected"},
        headers=auth(token),
    )
    assert response.status_code == 409
    assert "already in detected" in response.json()["error"]["message"]


def test_verification_can_fail_back_to_investigating(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    url = f"/api/v1/incidents/{incident['id']}/transitions"
    for target in ["triaging", "investigating", "root_cause_identified", "remediation_proposed",
                   "awaiting_approval", "executing", "verifying"]:
        assert client.post(url, json={"to_status": target}, headers=auth(token)).status_code == 200

    back = client.post(url, json={"to_status": "investigating", "message": "metrics still elevated"}, headers=auth(token))
    assert back.status_code == 200
    assert back.json()["status"] == "investigating"
    assert back.json()["events"][-1]["message"] == "metrics still elevated"


def test_reopening_a_resolved_incident_clears_resolved_at(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    url = f"/api/v1/incidents/{incident['id']}/transitions"
    for target in FULL_PATH:
        client.post(url, json={"to_status": target}, headers=auth(token))

    reopened = client.post(url, json={"to_status": "reopened"}, headers=auth(token))
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "reopened"
    assert reopened.json()["resolved_at"] is None


def test_unknown_incident_is_404(client):
    token = register(client)["access_token"]
    response = client.get(
        "/api/v1/incidents/6f1c1b9e-0000-4000-8000-000000000000", headers=auth(token)
    )
    assert response.status_code == 404


def test_malformed_incident_id_is_422_not_500(client):
    token = register(client)["access_token"]
    response = client.get("/api/v1/incidents/not-a-uuid", headers=auth(token))
    assert response.status_code == 422


def test_notes_append_to_the_timeline(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    response = client.post(
        f"/api/v1/incidents/{incident['id']}/notes",
        json={"message": "Paged the on-call engineer."},
        headers=auth(token),
    )
    assert response.status_code == 200
    events = response.json()["events"]
    assert events[-1]["event_type"] == "incident.note_added"
    assert events[-1]["message"] == "Paged the on-call engineer."


def test_references_increment_per_organization(client):
    a = register(client, email="a@example.com", org="Org A")
    b = register(client, email="b@example.com", org="Org B")
    first = create_incident(client, a["access_token"])
    second = create_incident(client, a["access_token"], title="Second incident")
    other = create_incident(client, b["access_token"])

    assert first["reference"] == "INC-000001"
    assert second["reference"] == "INC-000002"
    # A separate tenant starts its own numbering.
    assert other["reference"] == "INC-000001"


def test_pagination_envelope(client):
    token = register(client)["access_token"]
    for index in range(3):
        create_incident(client, token, title=f"Incident {index}")

    page1 = client.get("/api/v1/incidents?page=1&page_size=2", headers=auth(token)).json()
    page2 = client.get("/api/v1/incidents?page=2&page_size=2", headers=auth(token)).json()

    assert page1["total"] == 3 and page1["pages"] == 2
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1
    # Newest first.
    assert page1["items"][0]["reference"] == "INC-000003"


def test_page_size_is_bounded(client):
    token = register(client)["access_token"]
    assert client.get("/api/v1/incidents?page_size=1000", headers=auth(token)).status_code == 422


def test_filters(client):
    token = register(client)["access_token"]
    create_incident(client, token, title="Database connection pool exhausted", severity="sev1")
    create_incident(client, token, title="Checkout latency", severity="sev3")

    sev1 = client.get("/api/v1/incidents?severity=sev1", headers=auth(token)).json()
    search = client.get("/api/v1/incidents?search=latency", headers=auth(token)).json()
    by_status = client.get("/api/v1/incidents?status=resolved", headers=auth(token)).json()

    assert sev1["total"] == 1
    assert sev1["items"][0]["severity"] == "sev1"
    assert search["total"] == 1
    assert search["items"][0]["title"] == "Checkout latency"
    assert by_status["total"] == 0


def test_every_write_is_audited(client):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    client.post(
        f"/api/v1/incidents/{incident['id']}/transitions",
        json={"to_status": "triaging"},
        headers=auth(token),
    )
    logs = client.get("/api/v1/audit-logs", headers=auth(token)).json()["items"]
    actions = {row["action"] for row in logs}
    assert {"auth.registered", "incident.created", "incident.status_changed"} <= actions
    created = next(row for row in logs if row["action"] == "incident.created")
    assert created["resource_id"] == incident["id"]
    assert created["request_id"]


@pytest.mark.parametrize(
    "target",
    ["detected", "triaging", "escalated", "failed"],
)
def test_transitions_from_detected_only_go_where_the_map_says(client, target):
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    response = client.post(
        f"/api/v1/incidents/{incident['id']}/transitions",
        json={"to_status": target},
        headers=auth(token),
    )
    if target == "detected":
        assert response.status_code == 409
    else:
        assert response.status_code == 200


def test_api_timestamps_are_timezone_aware(client):
    """A naive timestamp is read as local time by the browser. Assert the API
    always emits an offset so the UI cannot show a timestamp hours off."""
    token = register(client)["access_token"]
    incident = create_incident(client, token)
    detail = client.get(f"/api/v1/incidents/{incident['id']}", headers=auth(token)).json()

    for field in ("detected_at", "created_at", "updated_at"):
        value = detail[field]
        assert value.endswith("Z") or "+" in value[10:], f"{field} is naive: {value}"
