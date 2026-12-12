from __future__ import annotations


def test_liveness_does_not_touch_dependencies(client):
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert body["checks"] == {}


def test_readiness_reports_database_and_provider(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    checks = response.json()["checks"]
    assert checks["database"]["status"] == "ok"
    assert checks["database"]["dialect"] == "sqlite"
    assert checks["infrastructure_provider"] == {
        "status": "ok",
        "provider": "mock",
        "synthetic": True,
    }


def test_request_id_header_is_returned_and_echoed(client):
    inbound = "abc12345-deadbeef-0001"
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": inbound})
    assert response.headers["X-Request-ID"] == inbound


def test_invalid_request_id_is_replaced(client):
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "bad id with spaces"})
    assert response.headers["X-Request-ID"] != "bad id with spaces"
    assert len(response.headers["X-Request-ID"]) == 32


def test_openapi_schema_builds(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/incidents" in paths
    assert "/api/v1/auth/register" in paths
