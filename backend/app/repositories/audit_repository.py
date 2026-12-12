from __future__ import annotations

import uuid
from typing import Any, Sequence

from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.repositories.base import OrgScopedRepository


def record_security_event(
    session: Session,
    *,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    outcome: str = "success",
    request_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    context: dict[str, Any] | None = None,
) -> AuditLog:
    """Write an audit row that belongs to no tenant (failed login, bad token).

    These rows are invisible to every organization's audit view; they exist for
    the platform operator. Keeping this separate from the scoped repository means
    a tenant can never read another tenant's pre-auth noise.
    """
    entry = AuditLog(
        organization_id=None,
        actor_user_id=actor_user_id,
        actor_type="user",
        action=action,
        outcome=outcome,
        request_id=request_id,
        ip_address=ip_address,
        user_agent=user_agent,
        context=context or {},
    )
    session.add(entry)
    session.flush()
    return entry


class AuditRepository(OrgScopedRepository[AuditLog]):
    """Append-only tenant audit trail: no update, no delete."""

    model = AuditLog

    def record(
        self,
        *,
        action: str,
        actor_user_id: uuid.UUID | None = None,
        actor_type: str = "user",
        resource_type: str | None = None,
        resource_id: str | None = None,
        outcome: str = "success",
        request_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            organization_id=self.organization_id,
            actor_user_id=actor_user_id,
            actor_type=actor_type,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            request_id=request_id,
            ip_address=ip_address,
            user_agent=user_agent,
            context=context or {},
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def page(self, *, offset: int, limit: int, action: str | None = None) -> tuple[Sequence[AuditLog], int]:
        stmt = self._scoped_select()
        if action:
            stmt = stmt.where(AuditLog.action == action)
        stmt = stmt.order_by(AuditLog.created_at.desc())
        return self.list_page(stmt, offset=offset, limit=limit)

    def recent(self, limit: int = 50) -> Sequence[AuditLog]:
        stmt = self._scoped_select().order_by(AuditLog.created_at.desc()).limit(limit)
        return self.session.execute(stmt).scalars().all()
