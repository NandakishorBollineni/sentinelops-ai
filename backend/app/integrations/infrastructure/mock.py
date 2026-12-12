"""Deterministic mock infrastructure.

Two modes, both deterministic:

1. **Scenario mode.** If the provider knows a scenario for a resource ref (loaded
   from `data/synthetic_incidents/`), every read is generated from that scenario's
   definition: metrics follow its baseline -> peak shape, logs are its log lines,
   deployments are its deployment history, topology is its dependency edges.
2. **Procedural mode.** Any other ref gets plausible steady-state telemetry derived
   from a hash of (seed, ref, metric, minute bucket).

No randomness at call time. The same request produces the same numbers on every
run, which is what makes investigation and evaluation reproducible. Every read is
marked synthetic; nothing here pretends to be AWS.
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
    Topology,
    TopologyEdge,
)
from app.integrations.infrastructure.scenarios import Scenario, ScenarioCatalog, get_catalog

_UNITS = {
    "cpu_utilization": "percent",
    "memory_utilization": "percent",
    "disk_utilization": "percent",
    "network_in_bytes": "bytes_per_second",
    "latency_p99_ms": "milliseconds",
    "error_rate": "percent",
    "request_rate": "requests_per_second",
}

_BASELINE = {
    "cpu_utilization": 28.0,
    "memory_utilization": 46.0,
    "disk_utilization": 55.0,
    "network_in_bytes": 1_200_000.0,
    "latency_p99_ms": 180.0,
    "error_rate": 0.4,
    "request_rate": 140.0,
}


def metric_name(metric: str | MetricName) -> str:
    return metric.value if isinstance(metric, MetricName) else str(metric)


def _unit_interval(*parts: object) -> float:
    """Stable pseudo-random number in [0,1) derived from the inputs."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _shape_value(shape: str, baseline: float, peak: float, progress: float) -> float:
    """progress runs 0.0 (window start) -> 1.0 (window end)."""
    if shape == "steady":
        return baseline
    if shape == "spike":
        # peak at the middle of the window, baseline at both ends
        return baseline + (peak - baseline) * (1 - abs(progress - 0.5) * 2)
    if shape == "decay":
        return peak - (peak - baseline) * progress
    return baseline + (peak - baseline) * progress  # ramp


class MockInfrastructureProvider(InfrastructureProvider):
    name = "mock"
    synthetic = True

    def __init__(
        self,
        *,
        scenario: str = "steady",
        seed: str = "sentinelops",
        catalog: ScenarioCatalog | None = None,
    ) -> None:
        self.scenario = scenario
        self.seed = seed
        self.catalog = catalog if catalog is not None else get_catalog()
        #: refs whose remediation has been applied in this process. A mock action
        #: has to have an effect, or verification could never be exercised; the
        #: effect is explicit, deterministic and labelled synthetic.
        self._remediated: set[str] = set()

    # -- helpers ------------------------------------------------------
    def _provenance(self, ref: str, scenario: Scenario | None = None) -> DataProvenance:
        source = f"mock://scenario/{scenario.id}" if scenario else f"mock://{ref}"
        return DataProvenance(
            provider=self.name,
            synthetic=True,
            collected_at=datetime.now(timezone.utc),
            source_ref=source,
        )

    def mark_remediated(self, provider_ref: str) -> None:
        self._remediated.add(provider_ref)

    def clear_remediation(self) -> None:
        self._remediated.clear()

    def is_remediated(self, provider_ref: str) -> bool:
        return provider_ref in self._remediated

    def list_scenarios(self) -> list[str]:
        return self.catalog.ids()

    # -- reads --------------------------------------------------------
    def describe_service(self, provider_ref: str) -> ResourceState:
        scenario = self.catalog.for_ref(provider_ref)
        tags = {"synthetic": "true"}
        if scenario:
            tags["scenario"] = scenario.id
        return ResourceState(
            resource_id=provider_ref,
            resource_type="mock-service",
            state="running",
            instance_type="mock.medium",
            region="mock-region-1",
            tags=tags,
        )

    def query_metrics(
        self, provider_ref: str, metric: str, *, window_minutes: int = 60, step_minutes: int = 1
    ) -> MetricSeries:
        if window_minutes <= 0 or step_minutes <= 0:
            raise ValueError("window_minutes and step_minutes must be positive")
        name = metric_name(metric)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        steps = max(1, window_minutes // step_minutes)
        scenario = self.catalog.for_ref(provider_ref)

        definition = None
        if scenario and provider_ref not in self._remediated:
            definition = next((m for m in scenario.metrics if m.metric == name), None)

        if provider_ref in self._remediated:
            # After a successful remediation the scenario's own baseline is the
            # healthy state: steady, no ramp.
            definition = next((m for m in scenario.metrics if m.metric == name), None) if scenario else None
        if definition is not None:
            unit = definition.unit
            if provider_ref in self._remediated:
                baseline, peak, shape = definition.baseline, definition.baseline, "steady"
            else:
                baseline, peak, shape = definition.baseline, definition.peak, definition.shape
        else:
            unit = _UNITS.get(name, "count")
            baseline = _BASELINE.get(name, 10.0)
            peak = baseline
            shape = self.scenario

        points: list[MetricPoint] = []
        for index in range(steps):
            bucket = now - timedelta(minutes=(steps - index) * step_minutes)
            progress = index / max(1, steps - 1)
            value = _shape_value(shape, baseline, peak, progress)
            jitter = (_unit_interval(self.seed, provider_ref, name, bucket.isoformat()) - 0.5) * max(
                0.5, abs(value) * 0.04
            )
            points.append(MetricPoint(timestamp=bucket, value=round(max(0.0, value + jitter), 3)))

        return MetricSeries(
            metric=name, unit=unit, points=tuple(points), provenance=self._provenance(provider_ref, scenario)
        )

    def query_logs(
        self, provider_ref: str, *, window_minutes: int = 60, limit: int = 100, level: LogLevel | None = None
    ) -> list[LogEntry]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        scenario = self.catalog.for_ref(provider_ref)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

        if scenario and provider_ref not in self._remediated:
            entries = [
                LogEntry(
                    timestamp=now - timedelta(minutes=entry.offset_minutes),
                    level=LogLevel(entry.level),
                    message=entry.message,
                    source=provider_ref,
                    attributes={"synthetic": True, "scenario": scenario.id},
                )
                for entry in scenario.logs
            ]
        else:
            entries = self._procedural_logs(provider_ref, window_minutes, limit)

        if level is not None:
            entries = [entry for entry in entries if entry.level == level]
        return sorted(entries, key=lambda e: e.timestamp)[:limit]

    def _procedural_logs(self, provider_ref: str, window_minutes: int, limit: int) -> list[LogEntry]:
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        catalogue = [
            (LogLevel.INFO, "request handled", "GET /health 200 in 3ms"),
            (LogLevel.INFO, "cache hit", "cache hit for key product:1042"),
            (LogLevel.WARNING, "slow query", "SELECT on orders took 1840ms"),
            (LogLevel.INFO, "request handled", "POST /checkout 200 in 212ms"),
        ]
        entries: list[LogEntry] = []
        for index in range(min(limit, max(1, window_minutes))):
            bucket = now - timedelta(minutes=index)
            log_level, message, detail = catalogue[
                int(_unit_interval(self.seed, provider_ref, bucket.isoformat()) * len(catalogue))
            ]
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
        scenario = self.catalog.for_ref(provider_ref)
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        if scenario:
            return [
                Deployment(
                    deployment_id=f"dep-{provider_ref}-{index}",
                    version=item.version,
                    deployed_at=now - timedelta(hours=item.hours_before),
                    deployed_by=item.deployed_by,
                    status="succeeded",
                    change_summary=item.change_summary,
                )
                for index, item in enumerate(scenario.deployments[:limit], start=1)
            ]
        return [
            Deployment(
                deployment_id=f"dep-{provider_ref}-{index}",
                version=f"1.{10 - index}.0",
                deployed_at=now - timedelta(hours=index * 6),
                deployed_by="ci-pipeline (synthetic)",
                status="succeeded",
                change_summary="routine dependency updates",
            )
            for index in range(1, min(limit, 3) + 1)
        ]

    def get_topology(self, provider_ref: str) -> Topology:
        scenario = self.catalog.for_ref(provider_ref)
        edges = (
            tuple(TopologyEdge(e.upstream, e.downstream, e.kind) for e in scenario.topology)
            if scenario
            else ()
        )
        # Edges are expressed in service names, which is what a dependency graph
        # is about; the root is reported as the scenario's service name too.
        root = scenario.service.name if scenario else provider_ref
        return Topology(root=root, edges=edges, provenance=self._provenance(provider_ref, scenario))

    # -- writes -------------------------------------------------------
    def restart_service(self, provider_ref: str, *, idempotency_key: str) -> ActionResult:
        return ActionResult(
            action="restart_service",
            resource_id=provider_ref,
            accepted=True,
            detail=f"synthetic restart recorded for {provider_ref} (idempotency_key={idempotency_key})",
            provenance=self._provenance(provider_ref, self.catalog.for_ref(provider_ref)),
        )

    def scale_service(
        self, provider_ref: str, *, desired_capacity: int, idempotency_key: str
    ) -> ActionResult:
        if desired_capacity < 0:
            raise ValueError("desired_capacity must be >= 0")
        return ActionResult(
            action="scale_service",
            resource_id=provider_ref,
            accepted=True,
            detail=f"synthetic scale to {desired_capacity} recorded for {provider_ref}",
            provenance=self._provenance(provider_ref, self.catalog.for_ref(provider_ref)),
        )
