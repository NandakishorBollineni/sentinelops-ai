from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models.enums import (
    ActorType,
    IncidentEventType,
    IncidentSeverity,
    IncidentStatus,
)
from app.models.incident import Incident, IncidentEvent
from app.repositories.base import OrgScopedRepository

#: Statuses that mean "this incident is finished"; a matching alert afterwards
#: opens a new incident instead of attaching to a closed one.
OPEN_EXCLUDED = (IncidentStatus.RESOLVED, IncidentStatus.FAILED)


class IncidentRepository(OrgScopedRepository[Incident]):
    model = Incident

    # -- reads --------------------------------------------------------
    def build_list_query(
        self,
        *,
        status: IncidentStatus | None = None,
        severity: IncidentSeverity | None = None,
        service_id: uuid.UUID | None = None,
        search: str | None = None,
    ):
        stmt = self._scoped_select()
        if status is not None:
            stmt = stmt.where(Incident.status == status)
        if severity is not None:
            stmt = stmt.where(Incident.severity == severity)
        if service_id is not None:
            stmt = stmt.where(Incident.service_id == service_id)
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(Incident.title.ilike(pattern) | Incident.reference.ilike(pattern))
        return stmt.order_by(Incident.created_at.desc(), Incident.sequence_number.desc())

    def list_incidents(self, *, offset: int, limit: int, **filters) -> tuple[Sequence[Incident], int]:
        return self.list_page(self.build_list_query(**filters), offset=offset, limit=limit)

    def find_open_by_fingerprint(self, fingerprint: str, *, since: datetime) -> Incident | None:
        stmt = (
            self._scoped_select()
            .where(
                Incident.fingerprint == fingerprint,
                Incident.status.notin_(OPEN_EXCLUDED),
                Incident.last_alert_at >= since,
            )
            .order_by(Incident.last_alert_at.desc())
        )
        return self.session.execute(stmt).scalars().first()

    def find_open_for_service(self, service_id: uuid.UUID, *, since: datetime) -> Incident | None:
        stmt = (
            self._scoped_select()
            .where(
                Incident.service_id == service_id,
                Incident.status.notin_(OPEN_EXCLUDED),
                Incident.created_at >= since,
            )
            .order_by(Incident.created_at.desc())
        )
        return self.session.execute(stmt).scalars().first()

    def get_by_reference(self, reference: str) -> Incident | None:
        stmt = self._scoped_select().where(Incident.reference == reference)
        return self.session.execute(stmt).scalar_one_or_none()

    def events_for(self, incident_id: uuid.UUID) -> list[IncidentEvent]:
        stmt = (
            select(IncidentEvent)
            .where(
                IncidentEvent.incident_id == incident_id,
                IncidentEvent.organization_id == self.organization_id,
            )
            .order_by(IncidentEvent.created_at, IncidentEvent.id)
        )
        return list(self.session.execute(stmt).scalars().all())

    def status_counts(self) -> dict[str, int]:
        stmt = (
            select(Incident.status, func.count())
            .where(Incident.organization_id == self.organization_id)
            .group_by(Incident.status)
        )
        return {str(status.value if hasattr(status, "value") else status): int(count)
                for status, count in self.session.execute(stmt).all()}

    # -- writes -------------------------------------------------------
    def _next_sequence_number(self) -> int:
        stmt = select(func.max(Incident.sequence_number)).where(
            Incident.organization_id == self.organization_id
        )
        current = self.session.execute(stmt).scalar_one_or_none()
        return int(current or 0) + 1

    def create(self, *, title: str, severity: IncidentSeverity, status: IncidentStatus,
               source, description: str | None = None, service_id: uuid.UUID | None = None,
               detected_at: datetime | None = None, created_by_user_id: uuid.UUID | None = None,
               labels: dict | None = None, max_attempts: int = 3) -> Incident:
        """Allocate the next per-org sequence number.

        Two concurrent inserts can compute the same number; the unique constraint
        (organization_id, sequence_number) rejects the loser and we retry. That is
        the portable approach: it behaves the same on SQLite and Postgres without
        an advisory lock or a separate counter table.
        """
        for attempt in range(1, max_attempts + 1):
            number = self._next_sequence_number()
            incident = Incident(
                organization_id=self.organization_id,
                sequence_number=number,
                reference=f"INC-{number:06d}",
                title=title.strip(),
                description=description,
                severity=severity,
                status=status,
                source=source,
                service_id=service_id,
                detected_at=detected_at or datetime.now(timezone.utc),
                created_by_user_id=created_by_user_id,
                labels=labels or {},
            )
            self.add(incident)
            try:
                self.session.flush()
                return incident
            except IntegrityError:
                self.session.rollback()
                if attempt == max_attempts:
                    raise
        raise RuntimeError("unreachable")  # pragma: no cover

    def add_event(
        self,
        incident: Incident,
        *,
        event_type: IncidentEventType,
        actor_type: ActorType,
        actor_user_id: uuid.UUID | None = None,
        from_status: IncidentStatus | None = None,
        to_status: IncidentStatus | None = None,
        message: str | None = None,
        payload: dict | None = None,
    ) -> IncidentEvent:
        event = IncidentEvent(
            organization_id=self.organization_id,
            incident_id=incident.id,
            event_type=event_type,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            from_status=from_status,
            to_status=to_status,
            message=message,
            payload=payload or {},
        )
        self.session.add(event)
        self.session.flush()
        return event
