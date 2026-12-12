"""Provider contract: deterministic mock, honest AWS stub, config-driven switch."""

from __future__ import annotations

import pytest

from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.infrastructure.aws import AwsInfrastructureProvider
from app.integrations.infrastructure.base import InfrastructureProvider, MetricName
from app.integrations.infrastructure.factory import get_infrastructure_provider, reset_provider_cache
from app.integrations.infrastructure.mock import MockInfrastructureProvider


def test_mock_provider_is_deterministic():
    first = MockInfrastructureProvider(seed="s1").query_metrics(
        "checkout-api", MetricName.CPU_UTILIZATION, window_minutes=10
    )
    second = MockInfrastructureProvider(seed="s1").query_metrics(
        "checkout-api", MetricName.CPU_UTILIZATION, window_minutes=10
    )
    assert [p.value for p in first.points] == [p.value for p in second.points]
    assert first.unit == "percent"


def test_mock_provider_labels_data_synthetic():
    series = MockInfrastructureProvider().query_metrics(
        "checkout-api", MetricName.ERROR_RATE, window_minutes=5
    )
    assert series.provenance.synthetic is True
    assert series.provenance.provider == "mock"
    assert len(series.points) == 5
    assert series.average is not None


def test_scenario_shapes_the_metric():
    """A ref with a scenario ramps to that scenario's peak; an unknown ref stays flat."""
    provider = MockInfrastructureProvider()
    steady = provider.query_metrics("unknown-service", "cpu_utilization", window_minutes=10)
    hot = provider.query_metrics("i-checkout-01", "cpu_utilization", window_minutes=10)
    assert hot.points[-1].value > 90
    assert steady.points[-1].value < 40
    assert hot.provenance.source_ref.endswith("/high_cpu")


def test_logs_are_bounded_and_labelled():
    logs = MockInfrastructureProvider(scenario="error_spike").query_logs(
        "svc", window_minutes=30, limit=10
    )
    assert 0 < len(logs) <= 10
    assert all(entry.source == "svc" for entry in logs)
    assert all(entry.attributes["synthetic"] is True for entry in logs)


def test_invalid_window_is_rejected():
    with pytest.raises(ValueError):
        MockInfrastructureProvider().query_metrics("svc", MetricName.CPU_UTILIZATION, window_minutes=0)


def test_aws_provider_fails_loudly_instead_of_returning_empty_data():
    provider = AwsInfrastructureProvider(region="us-east-1")
    assert isinstance(provider, InfrastructureProvider)
    with pytest.raises(ProviderNotConfiguredError) as excinfo:
        provider.describe_service("i-0123456789")
    assert excinfo.value.status_code == 503
    assert "Phase 3" in excinfo.value.message
    with pytest.raises(ProviderNotConfiguredError):
        provider.query_metrics("i-0123456789", MetricName.CPU_UTILIZATION)
    with pytest.raises(ProviderNotConfiguredError):
        provider.get_topology("i-0123456789")
    assert provider.health_check() is False


def test_factory_defaults_to_mock_and_switches_by_configuration(monkeypatch):
    from app.core.config import get_settings

    reset_provider_cache()
    assert get_infrastructure_provider().name == "mock"

    monkeypatch.setenv("SENTINELOPS_INFRASTRUCTURE_PROVIDER", "aws")
    get_settings.cache_clear()
    reset_provider_cache()
    assert get_infrastructure_provider().name == "aws"

    monkeypatch.setenv("SENTINELOPS_INFRASTRUCTURE_PROVIDER", "mock")
    get_settings.cache_clear()
    reset_provider_cache()
    assert get_infrastructure_provider().name == "mock"
