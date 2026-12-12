from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, Index, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.types import UTCDateTime
from app.models.base import Base, TenantMixin, UUIDPrimaryKeyMixin, utcnow
from app.models.enums import AlertDisposition, AlertSource


class Alert(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """One inbound alert, exactly as it arrived plus how it was handled.

    Kept even when it did not create an incident: "we received three alerts and
    merged them" is exactly what someone asks after an incident, and the raw
    payload is the only way to answer it later.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        # Redelivery idempotency: SNS retries and Alertmanager repeats are the
        # same alert, not a second one.
        UniqueConstraint(
            "organization_id", "source", "provider_alert_id", name="uq_alerts_org_source_provider_id"
        ),
        Index("ix_alerts_org_received", "organization_id", "received_at"),
        Index("ix_alerts_fingerprint", "organization_id", "fingerprint"),
    )

    source: Mapped[AlertSource] = mapped_column(
        SAEnum(AlertSource, native_enum=False, length=16, values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    provider_alert_id: Mapped[str] = mapped_column(String(255), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity_hint: Mapped[str | None] = mapped_column(String(16))
    service_ref: Mapped[str | None] = mapped_column(String(255))
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    disposition: Mapped[AlertDisposition] = mapped_column(
        SAEnum(
            AlertDisposition,
            native_enum=False,
            length=24,
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
