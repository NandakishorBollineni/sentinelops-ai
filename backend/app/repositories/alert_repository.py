from __future__ import annotations

import uuid
from typing import Sequence

from sqlalchemy import select

from app.models.alert import Alert
from app.models.enums import AlertSource
from app.repositories.base import OrgScopedRepository


class AlertRepository(OrgScopedRepository[Alert]):
    model = Alert

    def get_by_provider_id(self, source: AlertSource, provider_alert_id: str) -> Alert | None:
        stmt = self._scoped_select().where(
            Alert.source == source, Alert.provider_alert_id == provider_alert_id
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def create(self, **fields) -> Alert:  # type: ignore[no-untyped-def]
        alert = Alert(organization_id=self.organization_id, **fields)
        return self.add(alert)

    def page(self, *, offset: int, limit: int) -> tuple[Sequence[Alert], int]:
        stmt = self._scoped_select().order_by(Alert.received_at.desc())
        return self.list_page(stmt, offset=offset, limit=limit)
