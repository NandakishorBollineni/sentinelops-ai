"""The synthetic scenario catalogue: data quality, determinism, provider wiring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.integrations.infrastructure.base import MetricName
from app.integrations.infrastructure.mock import MockInfrastructureProvider
from app.integrations.infrastructure.scenarios import SCENARIO_DIR, load_catalog
from tests.conftest import auth, register

EXPECTED_SCENARIOS = {
    "high_cpu",
    "memory_exhaustion",
    "database_connection_failures",
    "application_500_errors",
    "deployment_regression",
    "disk_exhaustion",
    "network_latency",
    "lambda_timeout",
    "dependency_outage",
    "cascading_failure",
}


def test_all_ten_scenarios_load():
    catalog = load_catalog()
    assert len(catalog) == 10
    assert set(catalog.ids()) == EXPECTED_SCENARIOS


@pytest.mark.parametrize("scenario_id", sorted(EXPECTED_SCENARIOS))
def test_each_scenario_is_complete_enough_to_evaluate_against(scenario_id):
    scenario = load_catalog().get(scenario_id)
    assert scenario is not None
    assert scenario.metrics, "a scenario needs metrics"
    assert scenario.logs, "a scenario needs logs"
    assert scenario.expected_root_cause
    assert scenario.expected_evidence
    assert scenario.safe_remediation
    assert scenario.verification_criteria
    # The evidence has to be checkable: every item names its kind and the thing observed.
    for item in scenario.expected_evidence:
        assert ":" in item, item


def test_catalog_rejects_a_malformed_scenario(tmp_path: Path):
    from app.integrations.infrastructure.scenarios import ScenarioError

    (tmp_path / "broken.json").write_text(json.dumps({"id": "broken", "title": "x"}))
    with pytest.raises(ScenarioError, match="not a valid scenario"):
        load_catalog(tmp_path)


def test_catalog_rejects_a_filename_id_mismatch(tmp_path: Path):
    from app.integrations.infrastructure.scenarios import ScenarioError

    source = json.loads((SCENARIO_DIR / "high_cpu.json").read_text())
    source["service"]["provider_ref"] = "i-unique-ref-1"
    (tmp_path / "wrong_name.json").write_text(json.dumps(source))
    with pytest.raises(ScenarioError, match="filename must match"):
        load_catalog(tmp_path)


def test_scenario_metrics_ramp_to_the_peak_and_are_deterministic():
    provider = MockInfrastructureProvider()
    first = provider.query_metrics("i-checkout-01", MetricName.CPU_UTILIZATION, window_minutes=12)
    second = MockInfrastructureProvider().query_metrics("i-checkout-01", MetricName.CPU_UTILIZATION, window_minutes=12)

    assert [p.value for p in first.points] == [p.value for p in second.points]
    assert first.points[0].value < 45          # starts near the scenario baseline of 28
    assert first.points[-1].value > 90         # ends near the scenario peak of 97
    assert first.provenance.synthetic is True
    assert first.provenance.source_ref.endswith("/high_cpu")


def test_scenario_logs_and_deployments_come_from_the_definition():
    scenario = load_catalog().get("application_500_errors")
    provider = MockInfrastructureProvider()
    logs = provider.query_logs("i-checkout-02")
    assert {entry.message for entry in logs} == {entry.message for entry in scenario.logs}
    deployments = provider.list_deployments("i-checkout-02")
    assert deployments[0].version == scenario.deployments[0].version
    assert deployments[0].change_summary == scenario.deployments[0].change_summary


def test_topology_reports_the_scenario_edges():
    topology = MockInfrastructureProvider().get_topology("i-checkout-01")
    assert topology.root == "checkout-api"
    assert "payments-db" in topology.neighbours("checkout-api")


def test_cascading_scenario_has_a_deeper_graph_than_a_single_service_one():
    provider = MockInfrastructureProvider()
    cascading = provider.get_topology("db-payments-01")
    single = provider.get_topology("i-pricing-01")
    assert len(cascading.edges) > len(single.edges)


def test_scenario_endpoints_are_tenant_scoped(client):
    token = register(client)["access_token"]
    listing = client.get("/api/v1/scenarios", headers=auth(token)).json()
    assert {item["id"] for item in listing} == EXPECTED_SCENARIOS

    detail = client.get("/api/v1/scenarios/cascading_failure", headers=auth(token)).json()
    assert detail["service"] == "payments-db"
    assert len(detail["topology"]) == 3
    assert detail["verification_criteria"]

    assert client.get("/api/v1/scenarios/nope", headers=auth(token)).status_code == 404
    assert client.get("/api/v1/scenarios").status_code == 401
