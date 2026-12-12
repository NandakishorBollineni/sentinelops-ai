"""AWS provider - a typed stub, not an implementation.

This exists so the switch is configuration (`SENTINELOPS_INFRASTRUCTURE_PROVIDER=aws`)
rather than a rewrite. Every method raises ProviderNotConfiguredError with the
reason, so a misconfigured deployment fails visibly instead of returning empty
data that an agent could mistake for "no problem found".

Phase 3 fills these in with boto3 behind a read-only IAM role. Required
permissions are documented per method.
"""

from __future__ import annotations

import logging

from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.infrastructure.base import (
    ActionResult,
    Deployment,
    InfrastructureProvider,
    LogEntry,
    LogLevel,
    MetricName,
    MetricSeries,
    ResourceState,
    Topology,
)

logger = logging.getLogger(__name__)

_NOT_WIRED = (
    "The AWS provider is not wired up yet (planned for Phase 3). "
    "Set SENTINELOPS_INFRASTRUCTURE_PROVIDER=mock for a working local demo."
)


class AwsInfrastructureProvider(InfrastructureProvider):
    name = "aws"
    synthetic = False

    def __init__(self, *, region: str = "us-east-1") -> None:
        self.region = region
        logger.info("aws_provider_selected", extra={"region": region, "implemented": False})

    def _unavailable(self, operation: str) -> ProviderNotConfiguredError:
        logger.warning("aws_provider_not_implemented", extra={"operation": operation})
        return ProviderNotConfiguredError(_NOT_WIRED, details={"operation": operation})

    def describe_service(self, provider_ref: str) -> ResourceState:
        # Requires: ec2:DescribeInstances, lambda:GetFunctionConfiguration
        raise self._unavailable("describe_service")

    def query_metrics(
        self, provider_ref: str, metric: str, *, window_minutes: int = 60,
        step_minutes: int = 1,
    ) -> MetricSeries:
        # Requires: cloudwatch:GetMetricData
        raise self._unavailable("query_metrics")

    def query_logs(
        self, provider_ref: str, *, window_minutes: int = 60, limit: int = 100,
        level: LogLevel | None = None,
    ) -> list[LogEntry]:
        # Requires: logs:FilterLogEvents, logs:DescribeLogGroups
        raise self._unavailable("query_logs")

    def list_deployments(self, provider_ref: str, *, limit: int = 10) -> list[Deployment]:
        # Requires: codedeploy:ListDeployments or a CI API token (not an AWS API).
        raise self._unavailable("list_deployments")

    def get_topology(self, provider_ref: str) -> Topology:
        # Requires: tag:GetResources plus the org's own service catalogue.
        raise self._unavailable("get_topology")

    def restart_service(self, provider_ref: str, *, idempotency_key: str) -> ActionResult:
        # Requires: ec2:RebootInstances (write). Gated by the approval engine.
        raise self._unavailable("restart_service")

    def scale_service(self, provider_ref: str, *, desired_capacity: int, idempotency_key: str) -> ActionResult:
        # Requires: autoscaling:SetDesiredCapacity (write). Gated by the approval engine.
        raise self._unavailable("scale_service")

    def health_check(self) -> bool:
        return False
