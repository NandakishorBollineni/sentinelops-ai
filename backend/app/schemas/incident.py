from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import (
    ActorType,
    IncidentEventType,
    IncidentSeverity,
    IncidentSource,
    IncidentStatus,
)
from app.schemas.common import ORMModel


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str | None = Field(default=None, max_length=20_000)
    severity: IncidentSeverity
    source: IncidentSource = IncidentSource.MANUAL
    service_id: uuid.UUID | None = None
    detected_at: datetime | None = None
    labels: dict[str, Any] = Field(default_factory=dict)

    @field_validator("labels")
    @classmethod
    def _bounded_labels(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(value) > 40:
            raise ValueError("at most 40 labels")
        for key, item in value.items():
            if len(str(key)) > 64 or len(str(item)) > 256:
                raise ValueError("label keys max 64 chars, values max 256 chars")
        return value


class IncidentTransitionRequest(BaseModel):
    to_status: IncidentStatus
    message: str | None = Field(default=None, max_length=2000)


class IncidentEventOut(ORMModel):
    id: uuid.UUID
    event_type: IncidentEventType
    from_status: IncidentStatus | None
    to_status: IncidentStatus | None
    actor_type: ActorType
    actor_user_id: uuid.UUID | None
    message: str | None
    payload: dict[str, Any]
    created_at: datetime


class IncidentOut(ORMModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference: str
    title: str
    description: str | None
    severity: IncidentSeverity
    status: IncidentStatus
    source: IncidentSource
    service_id: uuid.UUID | None
    detected_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VerificationCriterion(BaseModel):
    """One thing the verifier checked after remediation ran."""

    criterion: str
    observed: str
    passed: bool


class VerificationOut(BaseModel):
    """What the stored records say about remediation, not what a report guessed.

    `executed` is false until an approval for this incident actually ran. When it
    is true, `criteria` is the list the verifier wrote to the timeline, and
    `recovered` is true only if every one of them passed.
    """

    executed: bool
    recovered: bool
    action: str | None = None
    target: str | None = None
    provider: str | None = None
    executed_at: datetime | None = None
    verified_at: datetime | None = None
    criteria: list[VerificationCriterion] = Field(default_factory=list)
    note: str


class IncidentDetail(IncidentOut):
    events: list[IncidentEventOut] = Field(default_factory=list)
    allowed_transitions: list[IncidentStatus] = Field(default_factory=list)
    verification: VerificationOut | None = None
