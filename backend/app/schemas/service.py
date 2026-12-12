from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import ServiceHealth, ServiceTier
from app.schemas.common import ORMModel


class ServiceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    environment: str = Field(default="production", max_length=40)
    owner_team: str | None = Field(default=None, max_length=160)
    tier: ServiceTier = ServiceTier.MEDIUM
    provider: str = Field(default="mock", max_length=32)
    provider_ref: str | None = Field(default=None, max_length=255)


class ServiceOut(ORMModel):
    id: uuid.UUID
    name: str
    environment: str
    owner_team: str | None
    tier: ServiceTier
    health: ServiceHealth
    provider: str
    provider_ref: str | None
    created_at: datetime
