"""Alert parsers: provider payload -> one normalized alert.

Each parser is pure: bytes in, `NormalizedAlert` out, no database, no network.
That is what makes webhook handling testable against real payload shapes, and it
keeps provider quirks in one file instead of leaking into the ingestion flow.

Payloads are untrusted input. Every field is bounded here (lengths, types,
allowed values) before anything reaches the database.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import ValidationError
from app.models.enums import AlertSource

MAX_TITLE = 300
MAX_DESCRIPTION = 5000
MAX_LABELS = 40


@dataclass(frozen=True)
class NormalizedAlert:
    source: AlertSource
    provider_alert_id: str
    title: str
    description: str | None
    severity_hint: str | None
    service_ref: str | None
    observed_at: datetime
    labels: dict[str, str] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        """Stable identity of "this same problem": source + resource + alert name.

        Deliberately excludes severity and description: a CPU alarm firing again
        with a new message is the same problem, not a new incident.
        """
        key = "|".join(
            [
                self.source.value,
                (self.service_ref or "").lower(),
                (self.labels.get("alertname") or self.title).lower().strip(),
            ]
        )
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def _labels(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, str] = {}
    for key, item in list(value.items())[:MAX_LABELS]:
        out[str(key)[:64]] = str(item)[:256]
    return out


def _parse_time(value: Any) -> datetime:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _loads(payload: Any) -> dict[str, Any]:
    if isinstance(payload, (bytes, str)):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValidationError("The webhook body is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValidationError("The webhook body must be a JSON object.")
    return payload


def parse_cloudwatch(payload: Any) -> NormalizedAlert | None:
    """CloudWatch alarm state change, optionally wrapped in an SNS envelope.

    Returns None for a state change that is not an alarm (OK / INSUFFICIENT_DATA):
    recovery notifications are recorded but must not open an incident.
    """
    body = _loads(payload)
    if "Message" in body and isinstance(body["Message"], str):
        try:
            body = _loads(body["Message"])
        except ValidationError as exc:
            raise ValidationError("The SNS envelope does not contain a JSON alarm payload.") from exc

    state = str(body.get("NewStateValue") or body.get("newStateValue") or "").upper()
    if state != "ALARM":
        return None

    alarm_name = _text(body.get("AlarmName") or body.get("alarmName"), MAX_TITLE) or "CloudWatch alarm"
    trigger = body.get("Trigger") if isinstance(body.get("Trigger"), dict) else {}
    metric_name = _text(trigger.get("MetricName"), 120)
    dimensions = trigger.get("Dimensions") if isinstance(trigger.get("Dimensions"), list) else []
    resource = None
    for dimension in dimensions[:5]:
        if isinstance(dimension, dict) and dimension.get("Value"):
            resource = _text(dimension.get("Value"), 255)
            break

    labels = {
        "alertname": alarm_name,
        "metric": metric_name or "",
        "region": _text(body.get("Region"), 32) or "",
        "state": state,
    }
    if body.get("AlarmArn"):
        labels["alarm_arn"] = _text(body.get("AlarmArn"), 256) or ""

    return NormalizedAlert(
        source=AlertSource.CLOUDWATCH,
        provider_alert_id=_text(body.get("AlarmArn") or alarm_name, 255) + "#" + state,
        title=alarm_name,
        description=_text(body.get("NewStateReason"), MAX_DESCRIPTION),
        severity_hint=_text((body.get("severity") or ""), 16),
        service_ref=resource,
        observed_at=_parse_time(body.get("StateChangeTime")),
        labels={k: v for k, v in labels.items() if v},
        raw=body,
    )


def parse_prometheus(payload: Any) -> NormalizedAlert | None:
    """Alertmanager webhook (v4): the first firing alert in the group.

    Alertmanager batches; each firing alert is ingested separately by the caller
    when it needs to, and this parser returns the first so a single request never
    creates a fan-out the caller cannot see.
    """
    body = _loads(payload)
    alerts = body.get("alerts")
    if not isinstance(alerts, list) or not alerts:
        raise ValidationError("The Alertmanager payload contains no alerts.")

    firing = [a for a in alerts if isinstance(a, dict) and a.get("status", "firing") == "firing"]
    if not firing:
        return None

    alert = firing[0]
    labels = _labels(alert.get("labels"))
    annotations = alert.get("annotations") if isinstance(alert.get("annotations"), dict) else {}
    alert_name = labels.get("alertname") or "Prometheus alert"
    service_ref = labels.get("service") or labels.get("job") or labels.get("instance")

    return NormalizedAlert(
        source=AlertSource.PROMETHEUS,
        provider_alert_id=_text(
            alert.get("fingerprint") or labels.get("alertname", "") + ":" + (service_ref or ""), 255
        )
        or "prometheus-alert",
        title=alert_name[:MAX_TITLE],
        description=_text(annotations.get("description") or annotations.get("summary"), MAX_DESCRIPTION),
        severity_hint=_text(labels.get("severity"), 16),
        service_ref=_text(service_ref, 255),
        observed_at=_parse_time(alert.get("startsAt")),
        labels=labels,
        raw=body,
    )


GENERIC_SEVERITIES = {"sev1", "sev2", "sev3", "sev4"}


def parse_generic(payload: Any) -> NormalizedAlert:
    """The REST ingestion shape: what a script or a CI job posts.

    `severity` is required here because there is no provider metadata to map from,
    and guessing a severity for a real incident is worse than rejecting the call.
    """
    body = _loads(payload)
    title = _text(body.get("title"), MAX_TITLE)
    if not title:
        raise ValidationError("`title` is required.", details={"field": "title"})

    severity = _text(body.get("severity"), 16)
    if severity is None or severity.lower() not in GENERIC_SEVERITIES:
        raise ValidationError(
            "`severity` must be one of sev1, sev2, sev3, sev4.",
            details={"field": "severity"},
        )

    labels = _labels(body.get("labels"))
    service_ref = _text(body.get("service_ref") or body.get("service"), 255)
    provider_id = _text(body.get("alert_id"), 255) or hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:32]

    return NormalizedAlert(
        source=AlertSource.GENERIC,
        provider_alert_id=provider_id,
        title=title,
        description=_text(body.get("description"), MAX_DESCRIPTION),
        severity_hint=severity.lower(),
        service_ref=service_ref,
        observed_at=_parse_time(body.get("detected_at")),
        labels=labels,
        raw=body,
    )


PARSERS = {
    AlertSource.CLOUDWATCH: parse_cloudwatch,
    AlertSource.PROMETHEUS: parse_prometheus,
    AlertSource.GENERIC: parse_generic,
}


def parse(source: AlertSource, payload: Any) -> NormalizedAlert | None:
    parser = PARSERS.get(source)
    if parser is None:  # pragma: no cover - guarded by the route enum
        raise ValidationError(f"Unsupported alert source: {source}")
    return parser(payload)
