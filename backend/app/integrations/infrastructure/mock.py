"""Deterministic mock infrastructure.

No randomness at call time: every value is a pure function of the resource ref,
the metric and the timestamp bucket, so the same scenario produces the same
numbers on every run. That is what makes incident investigation testable.

Every read is marked synthetic. Nothing here pretends to be AWS.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from app.integrations.infrastructure.base import (
    ActionResult,
    DataProvenance,
    Deployment,
    InfrastructureProvider,
    LogEntry,
    LogLevel,
    MetricName,
    MetricPoint,
    MetricSeries,
    ResourceState,
)

_METRIC_UNITS = {
    MetricName.CPU_UTILIZATION: "percent",
    MetricName.MEMORY_UTILIZATION: "percent",
    MetricName.DISK_UTILIZATION: "percent",
    MetricName.NETWORK_IN_BYTES: "bytes_per_second",
    MetricName.LATENCY_P99_MS: "milliseconds",
    MetricName.ERROR_RATE: "percent",
    MetricName.REQUEST_RATE: "requests_per_second",
}

_METRIC_BASELINE = {
    MetricName.CPU_UTILIZATION: 28.0,
    MetricName.MEMORY_UTILIZATION: 46.0,
    MetricName.DISK_UTILIZATION: 55.0,
    MetricName.NETWORK_IN_BYTES: 1_200_000.0,
    MetricName.LATENCY_P99_MS: 180.0,
    MetricName.ERROR_RATE: 0.4,
    MetricName.REQUEST_RATE: 140.0,
}


def _unit_interval(*parts: object) -> float:
    """Stable pseudo-random number in [0,1) derived from the inputs."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


class MockInfrastructureProvider(InfrastructureProvider):
    name = "mock"
    synthetic = True

    def __init__(self, *, scenario: str = "steady", seed: str = "sentinelops") -> None:
        self.scenario = scenario
        self.seed = seed

    # -- helpers ------------------------------------------------------
    def _provenance(self, ref: str) -> DataProvenance:
        return DataProvenance(
            provider=self.name,
            synthetic=True,
            collected_at=datetime.now(timezone.utc),
            source_ref=f"mock://{ref}",
        )

    def _shape(self, metric: MetricName, value: float, bucket: datetime, ref: str) -> float:
        """Apply the scenario on top of the metric baseline."""
        if self.scenario == "high_cpu" and metric == MetricName.CPU_UTILIZATION:
            return min(99.5, value + 55.0)
        if self.scenario == "memory_exhaustion" and metric == MetricName.MEMORY_UTILIZATION:
            return min(99.0, value + 45.0)
        if self.scenario == "disk_exhaustion" and metric == MetricName.DISK_UTILIZATION:
            return min(99.9, value + 40.0)
        if self.scenario == "error_spike" and metric == MetricName.ERROR_RATE:
            return min(100.0, value + 24.0)
        if self.scenario == "latency" and metric == MetricName.LATENCY_P99_MS:
            return value * 4.2
        return value

    # -- reads --------------------------------------------------------
    def describe_service(self, provider_ref: str) -> ResourceState:
        return ResourceState(
            resource_id=provider_ref,
            resource_type="mock-service",
            state="running",
            instance_type="mock.medium",
            region="mock-region-1",
            tags={"synthetic": "true", "scenario": self.scenario},
        )

    def query_metrics(
        self, provider_ref: str, metric: MetricName, *, window_minutes: int = 60,
        step_minutes: int = 1,
    ) -> MetricSeries:
        if window_minutes <= 0 or step_minutes <= 0:
            raise ValueError("window_minutes and step_minutes must be positive")
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        points: list[MetricPoint] = []
        baseline = _METRIC_BASELINE[metric]
        steps = max(1, window_minutes // step_minutes)
        for index in range(steps, 0, -1):
            bucket = now - timedelta(minutes=index * step_minutes)
            jitter = (_unit_interval(self.seed, provider_ref, metric.value, bucket.isoformat()) - 0.5) * (
                baseline * 0.18
            )
            value = self._shape(metric, max(0.0, baseline + jitter), bucket, provider_ref)
            points.append(MetricPoint(timestamp=bucket, value=round(value, 3)))
        return MetricSeries(
            metric=metric,
            unit=_METRIC_UNITS[metric],
            points=tuple(points),
            provenance=self._provenance(provider_ref),
        )

    def query_logs(
        self, provider_ref: str, *, window_minutes: int = 60, limit: int = 100,
        level: LogLevel | None = None,
    ) -> list[LogEntry]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        catalogue: list[tuple[LogLevel, str, str]] = [
            (LogLevel.INFO, "request handled", "GET /health 200 in 3ms"),
            (LogLevel.INFO, "cache hit", "cache hit for key product:1042"),
            (LogLevel.WARNING, "slow query", "SELECT on orders took 1840ms"),
            (LogLevel.ERROR, "upstream timeout", "payment-gateway timeout after 5000ms"),
            (LogLevel.ERROR, "unhandled exception", "HTTP 500 on POST /checkout"),
            (LogLevel.INFO, "request handled", "POST /checkout 200 in 212ms"),
        ]
        if self.scenario == "error_spike":
            catalogue = [
                (LogLevel.ERROR, "unhandled exception", "HTTP 500 on POST /checkout"),
                (LogLevel.ERROR, "db connection pool exhausted", "pool size 10, waiting 32"),
                (LogLevel.ERROR, "upstream timeout", "payment-gateway timeout after 5000ms"),
                (LogLevel.INFO, "request handled", "GET /health 200 in 2ms"),
            ]
        if self.scenario == "high_cpu":
            catalogue = [
                (LogLevel.WARNING, "event loop lag", "lag 812ms over 1s"),
                (LogLevel.ERROR, "request deadline exceeded", "GET /search exceeded 3000ms"),
                (LogLevel.INFO, "request handled", "GET /health 200 in 4ms"),
            ]
        if self.scenario == "memory_exhaustion":
            catalogue = [
                (LogLevel.WARNING, "heap pressure", "heap 92% of limit, gc pause 640ms"),
                (LogLevel.ERROR, "out of memory", "process exited with OOMKilled"),
                (LogLevel.INFO, "request handled", "GET /health 200 in 9ms"),
            ]
        if self.scenario == "disk_exhaustion":
            catalogue = [
                (LogLevel.ERROR, "no space left on device", "write failed: ENOSPC on /var/log"),
                (LogLevel.WARNING, "log rotation failed", "rotated file 0 bytes, disk 96% full"),
                (LogLevel.INFO, "request handled", "GET /health 200 in 3ms"),
            ]
        if self.scenario == "latency":
            catalogue = [
                (LogLevel.WARNING, "slow upstream", "inventory-service p99 2600ms"),
                (LogLevel.ERROR, "request deadline exceeded", "GET /catalog exceeded 3000ms"),
                (LogLevel.INFO, "request handled", "GET /health 200 in 5ms"),
            ]

        entries: list[LogEntry] = []
        total = min(limit, max(1, window_minutes))
        for index in range(total):
            bucket = now - timedelta(minutes=index)
            log_level, message, detail = catalogue[
                int(_unit_interval(self.seed, provider_ref, bucket.isoformat()) * len(catalogue))
            ]
            if level is not None and log_level != level:
                continue
            entries.append(
                LogEntry(
                    timestamp=bucket,
                    level=log_level,
                    message=f"{message}: {detail}",
                    source=provider_ref,
                    attributes={"synthetic": True, "scenario": self.scenario},
                )
            )
        return entries

    def list_deployments(self, provider_ref: str, *, limit: int = 10) -> list[Deployment]:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        deployments: list[Deployment] = []
        for index in range(1, min(limit, 5) + 1):
            deployed_at = now - timedelta(hours=index * 6)
            deployments.append(
                Deployment(
                    deployment_id=f"dep-{provider_ref}-{index}",
                    version=f"1.{10 - index}.0",
                    deployed_at=deployed_at,
                    deployed_by="ci-pipeline (synthetic)",
                    status="succeeded",
                    change_summary=(
                        "bump connection pool size 5 -> 10" if index == 1 else "routine dependency updates"
                    ),
                )
            )
        return deployments

    # -- writes -------------------------------------------------------
    def restart_service(self, provider_ref: str, *, idempotency_key: str) -> ActionResult:
        return ActionResult(
            action="restart_service",
            resource_id=provider_ref,
            accepted=True,
            detail=f"synthetic restart recorded for {provider_ref} (idempotency_key={idempotency_key})",
            provenance=self._provenance(provider_ref),
        )

    def scale_service(self, provider_ref: str, *, desired_capacity: int, idempotency_key: str) -> ActionResult:
        if desired_capacity < 0:
            raise ValueError("desired_capacity must be >= 0")
        return ActionResult(
            action="scale_service",
            resource_id=provider_ref,
            accepted=True,
            detail=f"synthetic scale to {desired_capacity} recorded for {provider_ref}",
            provenance=self._provenance(provider_ref),
        )
