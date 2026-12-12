from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.service import Service
from app.repositories.base import OrgScopedRepository


class ServiceRepository(OrgScopedRepository[Service]):
    model = Service

    def list_all(self) -> list[Service]:
        stmt = self._scoped_select().order_by(Service.name)
        return list(self.session.execute(stmt).scalars().all())

    def get_by_name(self, name: str) -> Service | None:
        stmt = self._scoped_select().where(Service.name == name)
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_provider_ref(self, provider_ref: str) -> Service | None:
        stmt = self._scoped_select().where(Service.provider_ref == provider_ref)
        return self.session.execute(stmt).scalars().first()

    def create(self, **fields) -> Service:  # type: ignore[no-untyped-def]
        service = Service(organization_id=self.organization_id, **fields)
        return self.add(service)

    def list_page_ordered(self, *, offset: int, limit: int) -> tuple[list[Service], int]:
        stmt = self._scoped_select().order_by(Service.name)
        rows, total = self.list_page(stmt, offset=offset, limit=limit)
        return list(rows), total
