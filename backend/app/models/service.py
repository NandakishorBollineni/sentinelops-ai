from __future__ import annotations

from sqlalchemy import Enum as SAEnum
from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import ServiceHealth, ServiceTier


class Service(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """A deployable unit the platform can reason about.

    `provider_ref` is the identifier the infrastructure provider understands
    (an EC2 instance id, a Lambda name, a mock handle). It is deliberately
    provider-specific and never shown as a fact the platform invented.
    """

    __tablename__ = "services"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_services_org_name"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    environment: Mapped[str] = mapped_column(String(40), nullable=False, default="production")
    owner_team: Mapped[str | None] = mapped_column(String(160))
    tier: Mapped[ServiceTier] = mapped_column(
        SAEnum(ServiceTier, native_enum=False, length=16, values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ServiceTier.MEDIUM,
    )
    health: Mapped[ServiceHealth] = mapped_column(
        SAEnum(ServiceHealth, native_enum=False, length=16, values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ServiceHealth.UNKNOWN,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="mock")
    provider_ref: Mapped[str | None] = mapped_column(String(255))
