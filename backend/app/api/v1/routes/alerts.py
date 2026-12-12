from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_alert_repo, require_org_principal
from app.core.pagination import PageParams, page_params
from app.repositories.alert_repository import AlertRepository
from app.schemas.alert import AlertOut
from app.schemas.common import PageResponse

router = APIRouter(prefix="/alerts", tags=["ingestion"])


@router.get("", response_model=PageResponse[AlertOut], summary="Recent inbound alerts and what happened to them")
def list_alerts(
    params: PageParams = Depends(page_params),
    repo: AlertRepository = Depends(get_alert_repo),
    _principal=Depends(require_org_principal),
) -> PageResponse[AlertOut]:
    rows, total = repo.page(offset=params.offset, limit=params.limit)
    return PageResponse[AlertOut](
        items=[AlertOut.model_validate(row) for row in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=(total + params.page_size - 1) // params.page_size,
    )
