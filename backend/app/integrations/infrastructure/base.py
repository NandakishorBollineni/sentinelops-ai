"""Infrastructure provider interface.

One interface, two implementations: `mock` (deterministic synthetic telemetry,
no cloud account) and `aws` (typed stub until Phase 3). Every read returns the
provider that produced it and whether the data is synthetic, so no surface can
present mock telemetry as production truth.

Read methods are the ones the investigation agents will call. Write methods exist
here but are intentionally narrow and always go through the approval engine that
lands in Phase 6; nothing in this module executes a write on its own.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any


class MetricName(str, Enum):
    CPU_UTILIZATION = "cpu_utilization"
    MEMORY_UTILIZATION = "memory_utilization"
    DISK_UTILIZATION = "disk_utilization"
    NETWORK_IN_BYTES = "network_in_bytes"
    LATENCY_P99_MS = "latency_p99_ms"
    ERROR_RATE = "error_rate"
    REQUEST_RATE = "request_rate"


class LogLevel(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass(frozen=True)
class DataProvenance:
    """Where a value came from. Travels with every read so the UI can label it."""

    provider: str
    synthetic: bool
    collected_at: datetime
    source_ref: str | None = None


@dataclass(frozen=True)
class MetricPoint:
    timestamp: datetime
    value: float


@dataclass(frozen=True)
class TopologyEdge:
    upstream: str
    downstream: str
    kind: str


@dataclass(frozen=True)
class Topology:
    root: str
    edges: tuple[TopologyEdge, ...]
    provenance: DataProvenance

    def neighbours(self, ref: str) -> list[str]:
        out: list[str] = []
        for edge in self.edges:
            if edge.upstream == ref:
                out.append(edge.downstream)
            elif edge.downstream == ref:
                out.append(edge.upstream)
        return sorted(set(out))


@dataclass(frozen=True)
class MetricSeries:
    metric: str
    unit: str
    points: tuple[MetricPoint, ...]
    provenance: DataProvenance

    @property
    def latest(self) -> MetricPoint | None:
        return self.points[-1] if self.points else None

    @property
    def average(self) -> float | None:
        if not self.points:
            return None
        return sum(p.value for p in self.points) / len(self.points)


@dataclass(frozen=True)
class LogEntry:
    timestamp: datetime
    level: LogLevel
    message: str
    source: str
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Deployment:
    deployment_id: str
    version: str
    deployed_at: datetime
    deployed_by: str
    status: str
    change_summary: str | None = None


@dataclass(frozen=True)
class ResourceState:
    resource_id: str
    resource_type: str
    state: str
    instance_type: str | None = None
    region: str | None = None
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ActionResult:
    action: str
    resource_id: str
    accepted: bool
    detail: str
    provenance: DataProvenance


class InfrastructureProvider(abc.ABC):
    """Read/write contract every provider must satisfy."""

    name: str
    synthetic: bool

    @abc.abstractmethod
    def describe_service(self, provider_ref: str) -> ResourceState: ...

    @abc.abstractmethod
    def query_metrics(
        self, provider_ref: str, metric: str, *, window_minutes: int = 60,
        step_minutes: int = 1,
    ) -> MetricSeries: ...

    @abc.abstractmethod
    def query_logs(
        self, provider_ref: str, *, window_minutes: int = 60, limit: int = 100,
        level: LogLevel | None = None,
    ) -> list[LogEntry]: ...

    @abc.abstractmethod
    def list_deployments(self, provider_ref: str, *, limit: int = 10) -> list[Deployment]: ...

    @abc.abstractmethod
    def get_topology(self, provider_ref: str) -> Topology: ...

    # -- writes (only ever called by the approval engine, Phase 6) -----
    @abc.abstractmethod
    def restart_service(self, provider_ref: str, *, idempotency_key: str) -> ActionResult: ...

    @abc.abstractmethod
    def scale_service(self, provider_ref: str, *, desired_capacity: int, idempotency_key: str) -> ActionResult: ...

    def health_check(self) -> bool:
        return True


def window_start(window_minutes: int, *, now: datetime | None = None) -> datetime:
    end = now or datetime.now().astimezone()
    return end - timedelta(minutes=window_minutes)
