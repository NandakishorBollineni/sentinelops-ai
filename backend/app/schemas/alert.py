from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import AlertDisposition, AlertSource
from app.schemas.common import ORMModel


class IngestionResponse(BaseModel):
    disposition: AlertDisposition = Field(description="what happened to this alert")
    alert_id: uuid.UUID
    incident_id: uuid.UUID | None = None
    incident_reference: str | None = None
    severity: str | None = None
    severity_reason: str | None = Field(
        default=None, description="which rule decided the severity"
    )
    note: str | None = None


class AlertOut(ORMModel):
    id: uuid.UUID
    source: AlertSource
    provider_alert_id: str
    title: str
    description: str | None
    severity_hint: str | None
    service_ref: str | None
    disposition: AlertDisposition
    incident_id: uuid.UUID | None
    observed_at: datetime
    received_at: datetime


class WebhookConfig(BaseModel):
    organization_slug: str
    endpoint: str
    secret: str = Field(description="per-organization HMAC secret; treat it as a password")
    signature_header: str
    timestamp_header: str
    organization_header: str
    algorithm: str = "HMAC-SHA256 over '<timestamp>.<raw body>'"
    example_curl: str
    rotation_note: str
    raw_payload_field: str | None = None


class ScenarioSummary(BaseModel):
    id: str
    title: str
    service: str
    provider_ref: str
    severity_hint: str
    expected_root_cause: str
    metric_count: int
    log_count: int
    deployment_count: int


class ScenarioDetail(ScenarioSummary):
    summary: str
    topology: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    logs: list[dict[str, Any]]
    deployments: list[dict[str, Any]]
    expected_evidence: list[str]
    safe_remediation: str
    verification_criteria: list[str]
