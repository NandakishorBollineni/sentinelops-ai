from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.exc import IntegrityError

from app.api.deps import Principal, get_service_repo, require_min_role, require_org_principal
from app.core.exceptions import ConflictError
from app.core.pagination import PageParams, page_params
from app.models.enums import OrgRole
from app.repositories.service_repository import ServiceRepository
from app.schemas.common import ErrorResponse, PageResponse
from app.schemas.service import ServiceCreate, ServiceOut

router = APIRouter(prefix="/services", tags=["services"])


@router.get("", response_model=PageResponse[ServiceOut], summary="List services in this organization")
def list_services(
    params: PageParams = Depends(page_params),
    repo: ServiceRepository = Depends(get_service_repo),
) -> PageResponse[ServiceOut]:
    rows, total = repo.list_page_ordered(offset=params.offset, limit=params.limit)
    return PageResponse[ServiceOut](
        items=[ServiceOut.model_validate(row) for row in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=(total + params.page_size - 1) // params.page_size,
    )


@router.post(
    "",
    response_model=ServiceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a service (admin+)",
    responses={409: {"model": ErrorResponse}},
)
def create_service(
    payload: ServiceCreate,
    principal: Principal = Depends(require_min_role(OrgRole.ADMIN)),
    repo: ServiceRepository = Depends(get_service_repo),
) -> ServiceOut:
    if repo.get_by_name(payload.name):
        raise ConflictError("A service with that name already exists.", details={"field": "name"})
    try:
        service = repo.create(**payload.model_dump())
        repo.session.commit()
    except IntegrityError as exc:
        repo.session.rollback()
        raise ConflictError("A service with that name already exists.", details={"field": "name"}) from exc
    repo.session.refresh(service)
    return ServiceOut.model_validate(service)
