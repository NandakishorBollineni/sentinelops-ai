"""Importing this package registers every table on `Base.metadata`.

Alembic's autogenerate imports this module, so a new model file must be added
here or it will silently never be migrated.
"""

from app.models.alert import Alert, AlertDisposition, AlertSource
from app.models.approval import ApprovalRequest, ExecutionLog
from app.models.audit import AuditLog
from app.models.base import Base
from app.models.incident import Incident, IncidentEvent
from app.models.knowledge import DocumentChunk, KnowledgeDocument
from app.models.organization import Organization, OrganizationMember
from app.models.service import Service
from app.models.user import User

__all__ = [
    "Alert",
    "ApprovalRequest",
    "ExecutionLog",
    "AlertDisposition",
    "AlertSource",
    "AuditLog",
    "Base",
    "DocumentChunk",
    "Incident",
    "KnowledgeDocument",
    "IncidentEvent",
    "Organization",
    "OrganizationMember",
    "Service",
    "User",
]
