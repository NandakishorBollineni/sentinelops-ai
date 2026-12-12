"""Severity assignment.

Deterministic code, not a model: severity decides who gets paged at 3am, and a
number a language model felt good about is not an acceptable input to that.

The rules are a small ordered list per source, with an explicit default. Anything
the mapping does not recognise lands on the default and says so in the audit trail.
"""

from __future__ import annotations

from app.models.enums import IncidentSeverity

#: metric name fragment -> severity when the provider sends no explicit severity
CLOUDWATCH_METRIC_RULES: tuple[tuple[tuple[str, ...], IncidentSeverity], ...] = (
    (("statuscheckfailed", "unhealthyhostcount"), IncidentSeverity.SEV1),
    (("cpuutilization", "memoryutilization", "diskutilization", "errorrate"), IncidentSeverity.SEV2),
    (("latency", "duration", "throttle", "ageofoldestmessage"), IncidentSeverity.SEV3),
)

#: Alertmanager severity label -> incident severity
PROMETHEUS_LABEL_RULES: dict[str, IncidentSeverity] = {
    "critical": IncidentSeverity.SEV1,
    "page": IncidentSeverity.SEV1,
    "high": IncidentSeverity.SEV2,
    "warning": IncidentSeverity.SEV2,
    "medium": IncidentSeverity.SEV3,
    "info": IncidentSeverity.SEV4,
    "low": IncidentSeverity.SEV4,
}

DEFAULT_SEVERITY = IncidentSeverity.SEV3


def _from_label(value: str | None) -> IncidentSeverity | None:
    if not value:
        return None
    candidate = value.strip().lower()
    for severity in IncidentSeverity:
        if candidate == severity.value:
            return severity
    return None


def severity_for_cloudwatch(alert_severity_hint: str | None, metric: str | None) -> tuple[IncidentSeverity, str]:
    explicit = _from_label(alert_severity_hint)
    if explicit:
        return explicit, "explicit severity in payload"
    metric_key = (metric or "").lower()
    for fragments, severity in CLOUDWATCH_METRIC_RULES:
        if any(fragment in metric_key for fragment in fragments):
            return severity, f"metric rule: {metric_key}"
    return DEFAULT_SEVERITY, "default (no rule matched)"


def severity_for_prometheus(alert_severity_hint: str | None) -> tuple[IncidentSeverity, str]:
    explicit = _from_label(alert_severity_hint)
    if explicit:
        return explicit, "explicit severity label"
    mapped = PROMETHEUS_LABEL_RULES.get((alert_severity_hint or "").strip().lower())
    if mapped:
        return mapped, f"label mapping: {alert_severity_hint}"
    return DEFAULT_SEVERITY, "default (no label mapping)"


def severity_for_generic(alert_severity_hint: str | None) -> tuple[IncidentSeverity, str]:
    explicit = _from_label(alert_severity_hint)
    if explicit:
        return explicit, "explicit severity in payload"
    return DEFAULT_SEVERITY, "default"


SEVERITY_RANK = {
    IncidentSeverity.SEV4: 1,
    IncidentSeverity.SEV3: 2,
    IncidentSeverity.SEV2: 3,
    IncidentSeverity.SEV1: 4,
}


def is_more_severe(candidate: IncidentSeverity, current: IncidentSeverity) -> bool:
    return SEVERITY_RANK[candidate] > SEVERITY_RANK[current]
