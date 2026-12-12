"""Importing this package registers every table on `Base.metadata`.

Alembic's autogenerate imports this module, so a new model file must be added
here or it will silently never be migrated.
"""

from app.models.alert import Alert, AlertDisposition, AlertSource
from app.models.audit import AuditLog
from app.models.base import Base
from app.models.incident import Incident, IncidentEvent
from app.models.organization import Organization, OrganizationMember
from app.models.service import Service
from app.models.user import User

__all__ = [
    "Alert",
    "AlertDisposition",
    "AlertSource",
    "AuditLog",
    "Base",
    "Incident",
    "IncidentEvent",
    "Organization",
    "OrganizationMember",
    "Service",
    "User",
]
