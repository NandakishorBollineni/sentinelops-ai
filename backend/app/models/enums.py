"""Domain enumerations.

Stored as VARCHAR with a check constraint (`native_enum=False`) rather than a
Postgres ENUM type: adding a value to a Postgres enum inside a transaction is a
migration hazard, and the lifecycle already has twelve states.
"""

from __future__ import annotations

import enum


class OrgRole(str, enum.Enum):
    OWNER = "owner"
    ADMIN = "admin"
    RESPONDER = "responder"
    VIEWER = "viewer"

    @property
    def rank(self) -> int:
        return _ROLE_RANK[self]


_ROLE_RANK = {
    OrgRole.VIEWER: 10,
    OrgRole.RESPONDER: 20,
    OrgRole.ADMIN: 30,
    OrgRole.OWNER: 40,
}


class IncidentSeverity(str, enum.Enum):
    SEV1 = "sev1"
    SEV2 = "sev2"
    SEV3 = "sev3"
    SEV4 = "sev4"


class IncidentStatus(str, enum.Enum):
    DETECTED = "detected"
    TRIAGING = "triaging"
    INVESTIGATING = "investigating"
    ROOT_CAUSE_IDENTIFIED = "root_cause_identified"
    REMEDIATION_PROPOSED = "remediation_proposed"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    FAILED = "failed"
    REOPENED = "reopened"


class IncidentSource(str, enum.Enum):
    API = "api"
    MANUAL = "manual"
    CLOUDWATCH = "cloudwatch"
    PROMETHEUS = "prometheus"
    WEBHOOK = "webhook"


class ActorType(str, enum.Enum):
    USER = "user"
    SYSTEM = "system"
    AGENT = "agent"


class IncidentEventType(str, enum.Enum):
    CREATED = "incident.created"
    STATUS_CHANGED = "incident.status_changed"
    SEVERITY_CHANGED = "incident.severity_changed"
    NOTE_ADDED = "incident.note_added"
    ASSIGNED = "incident.assigned"
    ALERT_RECEIVED = "incident.alert_received"
    ALERT_DUPLICATE = "incident.alert_duplicate"
    ALERT_CORRELATED = "incident.alert_correlated"
    SEVERITY_ESCALATED = "incident.severity_escalated"


class ServiceTier(str, enum.Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ServiceHealth(str, enum.Enum):
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"


class AlertSource(str, enum.Enum):
    CLOUDWATCH = "cloudwatch"
    PROMETHEUS = "prometheus"
    GENERIC = "generic"


class AlertDisposition(str, enum.Enum):
    CREATED_INCIDENT = "created_incident"
    DUPLICATE = "duplicate"
    CORRELATED = "correlated"
    REJECTED = "rejected"


class RiskClass(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {"low": 1, "medium": 2, "high": 3, "critical": 4}[self.value]


class ApprovalStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTED = "executed"
    FAILED = "failed"
