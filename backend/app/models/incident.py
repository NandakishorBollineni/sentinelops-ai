from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.types import UTCDateTime
from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.models.enums import ActorType, IncidentEventType, IncidentSeverity, IncidentSource, IncidentStatus


def _enum(enum_cls, length: int = 32):
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
    )


class Incident(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("organization_id", "reference", name="uq_incidents_org_reference"),
        UniqueConstraint("organization_id", "sequence_number", name="uq_incidents_org_sequence"),
        Index("ix_incidents_org_status_created", "organization_id", "status", "created_at"),
        Index("ix_incidents_org_severity_created", "organization_id", "severity", "created_at"),
    )

    # Human-facing id, unique per organization: INC-000042.
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reference: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[IncidentSeverity] = mapped_column(_enum(IncidentSeverity), nullable=False)
    status: Mapped[IncidentStatus] = mapped_column(
        _enum(IncidentStatus), nullable=False, default=IncidentStatus.DETECTED
    )
    source: Mapped[IncidentSource] = mapped_column(_enum(IncidentSource), nullable=False)
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("services.id", ondelete="SET NULL"), index=True
    )
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    # Deduplication and correlation keys. `fingerprint` identifies "the same
    # alert firing again"; correlation uses service + recency instead.
    fingerprint: Mapped[str | None] = mapped_column(String(64), index=True)
    alert_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    last_alert_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    labels: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    events: Mapped[list["IncidentEvent"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentEvent.created_at",
    )


class IncidentEvent(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only timeline. Written in the same transaction as the change it
    records, so an incident can never show a status with no history behind it."""

    __tablename__ = "incident_events"
    __table_args__ = (
        Index("ix_incident_events_incident_created", "incident_id", "created_at"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[IncidentEventType] = mapped_column(
        _enum(IncidentEventType, 48), nullable=False
    )
    from_status: Mapped[IncidentStatus | None] = mapped_column(_enum(IncidentStatus))
    to_status: Mapped[IncidentStatus | None] = mapped_column(_enum(IncidentStatus))
    actor_type: Mapped[ActorType] = mapped_column(_enum(ActorType, 16), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    message: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="events")
