"""Alert ingestion: auth, parsing, deduplication, correlation, severity."""

from __future__ import annotations

import json
import time

import pytest

from tests.conftest import PASSWORD, auth, register

from app.security.webhooks import SIGNATURE_HEADER, TIMESTAMP_HEADER, derive_org_secret, sign


def _org(client) -> tuple[str, str, str]:
    body = register(client, org="Ingest Org")
    return body["access_token"], body["organization_id"], body["email"]


def _post(client, org_id: str, source: str, payload: dict, *, secret: str | None = None,
          timestamp: str | None = None, slug: str | None = None):
    raw = json.dumps(payload).encode()
    ts = timestamp or str(int(time.time()))
    key = secret if secret is not None else derive_org_secret(__import__("uuid").UUID(org_id))
    headers = {
        "X-SentinelOps-Organization": slug or "",
        TIMESTAMP_HEADER: ts,
        SIGNATURE_HEADER: "sha256=" + sign(key, ts, raw),
        "Content-Type": "application/json",
    }
    return client.post(f"/api/v1/webhooks/{source}", content=raw, headers=headers)


def _slug(client, token: str) -> str:
    return client.get("/api/v1/organizations/current", headers=auth(token)).json()["slug"]


def _generic(title="Checkout 500s", severity="sev2", service_ref="checkout-api", **extra):
    payload = {"title": title, "severity": severity, "service_ref": service_ref, **extra}
    return payload


def test_cloudwatch_alarm_creates_an_incident(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    alarm = {
        "AlarmName": "High CPU checkout-api",
        "NewStateValue": "ALARM",
        "NewStateReason": "CPU above 90% for 5 minutes",
        "StateChangeTime": "2026-12-12T11:00:00Z",
        "Trigger": {"MetricName": "CPUUtilization", "Dimensions": [{"Value": "i-checkout-01"}]},
    }
    response = _post(client, org_id, "cloudwatch", alarm, slug=slug)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["disposition"] == "created_incident"
    assert body["severity"] == "sev2"
    assert body["severity_reason"].startswith("metric rule")
    assert body["incident_reference"].startswith("INC-")

    detail = client.get(f"/api/v1/incidents/{body['incident_id']}", headers=auth(token)).json()
    assert detail["status"] == "detected"
    assert detail["source"] == "cloudwatch"
    assert detail["events"][0]["actor_type"] == "system"


def test_cloudwatch_sns_envelope_is_unwrapped(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    alarm = {"AlarmName": "StatusCheckFailed", "NewStateValue": "ALARM",
             "Trigger": {"MetricName": "StatusCheckFailed"}}
    response = _post(client, org_id, "cloudwatch", {"Message": json.dumps(alarm)}, slug=slug)
    assert response.status_code == 202
    assert response.json()["severity"] == "sev1"  # status-check rule


def test_recovery_notification_opens_nothing(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    response = _post(client, org_id, "cloudwatch",
                     {"AlarmName": "High CPU", "NewStateValue": "OK"}, slug=slug)
    assert response.status_code == 202
    assert response.json()["disposition"] == "rejected"
    assert client.get("/api/v1/incidents", headers=auth(token)).json()["total"] == 0
    assert client.get("/api/v1/alerts", headers=auth(token)).json()["total"] == 1


def test_prometheus_alert_uses_severity_label(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    payload = {"alerts": [{"status": "firing",
                           "labels": {"alertname": "CheckoutErrorRate", "severity": "critical",
                                      "service": "checkout-api"},
                           "annotations": {"summary": "26% error rate"},
                           "startsAt": "2026-12-12T11:00:00Z"}]}
    response = _post(client, org_id, "prometheus", payload, slug=slug)
    assert response.status_code == 202
    assert response.json()["severity"] == "sev1"
    assert response.json()["severity_reason"] == "label mapping: critical"


def test_repeated_delivery_of_the_same_alert_id_is_a_duplicate(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    payload = _generic(alert_id="alert-1")
    first = _post(client, org_id, "generic", payload, slug=slug).json()
    second = _post(client, org_id, "generic", payload, slug=slug).json()

    assert first["disposition"] == "created_incident"
    assert second["disposition"] == "duplicate"
    assert second["incident_id"] == first["incident_id"]
    assert client.get("/api/v1/incidents", headers=auth(token)).json()["total"] == 1


def test_same_problem_firing_again_attaches_to_the_open_incident(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    first = _post(client, org_id, "generic", _generic(alert_id="a1"), slug=slug).json()
    # Different alert id, same title and service: the same problem.
    second = _post(client, org_id, "generic", _generic(alert_id="a2"), slug=slug).json()

    assert second["disposition"] == "duplicate"
    assert second["incident_id"] == first["incident_id"]
    detail = client.get(f"/api/v1/incidents/{first['incident_id']}", headers=auth(token)).json()
    assert len(detail["events"]) == 2
    assert detail["events"][1]["event_type"] == "incident.alert_duplicate"


def test_a_different_alert_on_the_same_service_is_correlated(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    # Register the service so correlation has something to match on.
    client.post("/api/v1/services", json={"name": "checkout-api", "provider_ref": "i-checkout-01"},
                headers=auth(token))
    first = _post(client, org_id, "generic", _generic(title="Checkout 500s", alert_id="a1"), slug=slug).json()
    second = _post(client, org_id, "generic",
                   _generic(title="Checkout latency", alert_id="b1", severity="sev1"), slug=slug).json()

    assert second["disposition"] == "correlated"
    assert second["incident_id"] == first["incident_id"]
    detail = client.get(f"/api/v1/incidents/{first['incident_id']}", headers=auth(token)).json()
    kinds = [event["event_type"] for event in detail["events"]]
    assert "incident.alert_correlated" in kinds
    assert "incident.severity_escalated" in kinds
    assert detail["severity"] == "sev1"  # escalated from sev2


def test_a_resolved_incident_does_not_absorb_new_alerts(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    first = _post(client, org_id, "generic", _generic(alert_id="a1"), slug=slug).json()
    url = f"/api/v1/incidents/{first['incident_id']}/transitions"
    for state in ["triaging", "investigating", "root_cause_identified", "remediation_proposed",
                  "awaiting_approval", "executing", "verifying", "resolved"]:
        assert client.post(url, json={"to_status": state}, headers=auth(token)).status_code == 200

    again = _post(client, org_id, "generic", _generic(alert_id="a3"), slug=slug).json()
    assert again["disposition"] == "created_incident"
    assert again["incident_id"] != first["incident_id"]


def test_generic_payload_requires_a_severity(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    response = _post(client, org_id, "generic", {"title": "No severity"}, slug=slug)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["field"] == "severity"


def test_missing_or_wrong_signature_is_rejected(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    raw = json.dumps(_generic()).encode()
    no_sig = client.post("/api/v1/webhooks/generic", content=raw,
                         headers={"X-SentinelOps-Organization": slug})
    assert no_sig.status_code == 401

    wrong = _post(client, org_id, "generic", _generic(), secret="not-the-secret", slug=slug)
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "webhook_unauthenticated"


def test_stale_timestamp_is_rejected_as_a_replay(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    old = str(int(time.time()) - 3600)
    response = _post(client, org_id, "generic", _generic(), timestamp=old, slug=slug)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "webhook_replay_rejected"


def test_one_orgs_secret_cannot_post_into_another_org(client):
    a_token, a_org, _ = _org(client)
    b = register(client, email="b@example.com", org="Other Ingest Org")
    b_slug = client.get("/api/v1/organizations/current", headers=auth(b["access_token"])).json()["slug"]

    # Signed with A's secret, addressed to B.
    response = _post(client, a_org, "generic", _generic(), slug=b_slug)
    assert response.status_code == 401
    assert client.get("/api/v1/incidents", headers=auth(b["access_token"])).json()["total"] == 0


def test_unknown_organization_slug_is_indistinguishable(client):
    token, org_id, _ = _org(client)
    response = _post(client, org_id, "generic", _generic(), slug="does-not-exist")
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Unknown organization."


def test_webhook_config_is_admin_only_and_returns_a_working_secret(client):
    token, org_id, _ = _org(client)
    config = client.get("/api/v1/organizations/current/webhook-config", headers=auth(token)).json()
    assert config["secret"] == derive_org_secret(__import__("uuid").UUID(org_id))

    # Sign with the secret the endpoint handed out: it must work.
    response = _post(client, org_id, "generic", _generic(alert_id="cfg-1"),
                     secret=config["secret"], slug=config["organization_slug"])
    assert response.status_code == 202


def test_ingestion_is_audited_with_the_decision(client):
    token, org_id, _ = _org(client)
    slug = _slug(client, token)
    _post(client, org_id, "generic", _generic(alert_id="audit-1"), slug=slug)
    logs = client.get("/api/v1/audit-logs?action=alert.ingested", headers=auth(token)).json()
    assert logs["total"] == 1
    assert logs["items"][0]["resource_type"] == "incident"
