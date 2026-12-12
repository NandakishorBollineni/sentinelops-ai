from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Enum as SAEnum
from sqlalchemy import ForeignKey, Index, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.types import UTCDateTime
from app.models.base import Base, TenantMixin, UUIDPrimaryKeyMixin, utcnow
from app.models.enums import ApprovalStatus, RiskClass


def _enum(enum_cls, length: int = 16):
    return SAEnum(enum_cls, native_enum=False, length=length, values_callable=lambda e: [m.value for m in e])


class ApprovalRequest(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """A proposed action waiting for a human, and the record of what happened.

    `idempotency_key` is unique: one approval authorises exactly one execution,
    ever. An expired or rejected row can never be executed, and the executor
    re-reads the row inside the transaction that records the execution.
    """

    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_approvals_org_idempotency"),
        Index("ix_approvals_org_status", "organization_id", "status"),
        Index("ix_approvals_incident", "incident_id"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    risk_class: Mapped[RiskClass] = mapped_column(_enum(RiskClass), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)
    rollback_plan: Mapped[str | None] = mapped_column(Text)
    action_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[ApprovalStatus] = mapped_column(
        _enum(ApprovalStatus, 16), nullable=False, default=ApprovalStatus.PENDING
    )
    requested_by: Mapped[str] = mapped_column(String(40), nullable=False, default="agent")
    approver_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    execution_detail: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class ExecutionLog(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """One provider call that changed something, with its outcome."""

    __tablename__ = "execution_logs"
    __table_args__ = (Index("ix_execution_logs_org_created", "organization_id", "created_at"),)

    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("approval_requests.id", ondelete="SET NULL")
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("incidents.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    accepted: Mapped[bool] = mapped_column(nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
