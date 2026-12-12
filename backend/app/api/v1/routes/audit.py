from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from datetime import datetime
import uuid

from app.api.deps import get_audit_repo, require_min_role
from app.core.pagination import PageParams, page_params
from app.models.enums import OrgRole
from app.repositories.audit_repository import AuditRepository
from app.schemas.common import PageResponse

router = APIRouter(prefix="/audit-logs", tags=["audit"])


class AuditLogOut(BaseModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_type: str
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    request_id: str | None
    created_at: datetime


@router.get(
    "",
    response_model=PageResponse[AuditLogOut],
    summary="Tenant audit trail (admin+)",
)
def list_audit_logs(
    params: PageParams = Depends(page_params),
    action: str | None = Query(default=None, max_length=80),
    repo: AuditRepository = Depends(get_audit_repo),
    _principal=Depends(require_min_role(OrgRole.ADMIN)),
) -> PageResponse[AuditLogOut]:
    rows, total = repo.page(offset=params.offset, limit=params.limit, action=action)
    return PageResponse[AuditLogOut](
        items=[AuditLogOut.model_validate(row, from_attributes=True) for row in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=(total + params.page_size - 1) // params.page_size,
    )
