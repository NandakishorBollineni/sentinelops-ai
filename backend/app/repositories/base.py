"""Repository layer: the only place that talks to the database.

Tenant isolation is structural. An org-scoped repository cannot be constructed
without an organization id, and every statement it builds carries
`organization_id = :org`. Routes never build queries; if a future query forgets
the filter, that is a bug in one class rather than in every endpoint.
"""

from __future__ import annotations

import uuid
from typing import Generic, Sequence, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError

ModelT = TypeVar("ModelT")


class OrgScopedRepository(Generic[ModelT]):
    model: type[ModelT]
    #: set False only for tables without an organization_id column
    tenant_scoped: bool = True

    def __init__(self, session: Session, organization_id: uuid.UUID | None) -> None:
        if self.tenant_scoped and organization_id is None:
            # Refusing here is deliberate: an unscoped repository is how tenant
            # leaks happen, and it should fail loudly in development.
            raise ValueError(
                f"{type(self).__name__} requires an organization_id; refusing to run unscoped"
            )
        self.session = session
        self.organization_id = organization_id

    # -- helpers ------------------------------------------------------
    def _scoped_select(self) -> Select:
        stmt = select(self.model)
        if self.tenant_scoped:
            stmt = stmt.where(self.model.organization_id == self.organization_id)  # type: ignore[attr-defined]
        return stmt

    def _count(self, stmt: Select) -> int:
        subquery = stmt.with_only_columns(
            func.count(), maintain_column_froms=True
        ).order_by(None)
        return int(self.session.execute(subquery).scalar_one())

    def get(self, entity_id: uuid.UUID) -> ModelT | None:
        stmt = self._scoped_select().where(self.model.id == entity_id)  # type: ignore[attr-defined]
        return self.session.execute(stmt).scalar_one_or_none()

    def get_or_raise(self, entity_id: uuid.UUID, *, resource: str = "Resource") -> ModelT:
        entity = self.get(entity_id)
        if entity is None:
            # Deliberately 404, not 403, for a row in another tenant: a 403 would
            # confirm that the id exists somewhere else.
            raise NotFoundError(f"{resource} not found.", details={"id": str(entity_id)})
        return entity

    def list_page(
        self, stmt: Select, *, offset: int, limit: int
    ) -> tuple[Sequence[ModelT], int]:
        total = self._count(stmt)
        rows = self.session.execute(stmt.offset(offset).limit(limit)).scalars().all()
        return rows, total

    def add(self, entity: ModelT) -> ModelT:
        if self.tenant_scoped:
            entity_org = getattr(entity, "organization_id", None)
            if entity_org != self.organization_id:
                raise ValueError("entity organization_id does not match repository scope")
        self.session.add(entity)
        return entity
