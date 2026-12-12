"""Incident endpoints.

Reads need viewer, writes need responder, and nothing here can skip the state
machine: `POST /{id}/transitions` is the only way status changes.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel

from app.api.deps import Principal, get_incident_repo, get_incident_service, require_min_role, require_org_principal
from app.api.deps import _client_meta
from app.core.pagination import PageParams, page_params
from app.models.enums import IncidentSeverity, IncidentStatus, OrgRole
from app.repositories.incident_repository import IncidentRepository
from app.schemas.common import ErrorResponse, PageResponse
from app.schemas.incident import (
    IncidentCreate,
    IncidentDetail,
    IncidentEventOut,
    IncidentOut,
    IncidentTransitionRequest,
    VerificationOut,
)
from app.agents.contracts import InvestigationReport
from app.services.incident_service import IncidentService
from app.services.investigation_service import InvestigationService

router = APIRouter(prefix="/incidents", tags=["incidents"])


class StatusCounts(BaseModel):
    counts: dict[str, int]
    total: int


@router.get("/stats/status-counts", response_model=StatusCounts, summary="Incident counts by status")
def status_counts(
    repo: IncidentRepository = Depends(get_incident_repo),
) -> StatusCounts:
    counts = repo.status_counts()
    return StatusCounts(counts=counts, total=sum(counts.values()))


@router.post(
    "",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Open an incident (responder+)",
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_incident(
    payload: IncidentCreate,
    request: Request,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    service: IncidentService = Depends(get_incident_service),
) -> IncidentOut:
    ip, user_agent = _client_meta(request)
    incident = service.create(
        actor=principal.user,
        title=payload.title,
        severity=payload.severity,
        source=payload.source,
        description=payload.description,
        service_id=payload.service_id,
        detected_at=payload.detected_at,
        labels=payload.labels,
        ip_address=ip,
        user_agent=user_agent,
    )
    return IncidentOut.model_validate(incident)


@router.get("", response_model=PageResponse[IncidentOut], summary="List incidents in this organization")
def list_incidents(
    params: PageParams = Depends(page_params),
    status_filter: IncidentStatus | None = Query(default=None, alias="status"),
    severity: IncidentSeverity | None = Query(default=None),
    service_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    repo: IncidentRepository = Depends(get_incident_repo),
) -> PageResponse[IncidentOut]:
    rows, total = repo.list_incidents(
        offset=params.offset,
        limit=params.limit,
        status=status_filter,
        severity=severity,
        service_id=service_id,
        search=search,
    )
    return PageResponse[IncidentOut](
        items=[IncidentOut.model_validate(row) for row in rows],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=(total + params.page_size - 1) // params.page_size,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentDetail,
    summary="One incident with its timeline and the transitions currently allowed",
    responses={404: {"model": ErrorResponse}},
)
def get_incident(
    incident_id: uuid.UUID,
    service: IncidentService = Depends(get_incident_service),
) -> IncidentDetail:
    incident, events = service.detail(incident_id)
    detail = IncidentDetail.model_validate(incident)
    detail.events = [IncidentEventOut.model_validate(event) for event in events]
    detail.allowed_transitions = service.transitions_for(incident)
    detail.verification = VerificationOut(**service.verification(incident_id))
    return detail


@router.get(
    "/{incident_id}/events",
    response_model=list[IncidentEventOut],
    summary="Append-only incident timeline",
)
def get_events(
    incident_id: uuid.UUID,
    service: IncidentService = Depends(get_incident_service),
) -> list[IncidentEventOut]:
    _incident, events = service.detail(incident_id)
    return [IncidentEventOut.model_validate(event) for event in events]


@router.post(
    "/{incident_id}/transitions",
    response_model=IncidentDetail,
    summary="Move an incident to another status (responder+)",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def transition_incident(
    incident_id: uuid.UUID,
    payload: IncidentTransitionRequest,
    request: Request,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    service: IncidentService = Depends(get_incident_service),
) -> IncidentDetail:
    ip, user_agent = _client_meta(request)
    service.transition(
        actor=principal.user,
        incident_id=incident_id,
        to_status=payload.to_status,
        message=payload.message,
        ip_address=ip,
        user_agent=user_agent,
    )
    incident, events = service.detail(incident_id)
    detail = IncidentDetail.model_validate(incident)
    detail.events = [IncidentEventOut.model_validate(event) for event in events]
    detail.allowed_transitions = service.transitions_for(incident)
    return detail


class NoteRequest(BaseModel):
    message: str


@router.post(
    "/{incident_id}/notes",
    response_model=IncidentDetail,
    summary="Add a note to the incident timeline (responder+)",
)
def add_note(
    incident_id: uuid.UUID,
    payload: NoteRequest,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    service: IncidentService = Depends(get_incident_service),
) -> IncidentDetail:
    service.add_note(actor=principal.user, incident_id=incident_id, message=payload.message)
    incident, events = service.detail(incident_id)
    detail = IncidentDetail.model_validate(incident)
    detail.events = [IncidentEventOut.model_validate(event) for event in events]
    detail.allowed_transitions = service.transitions_for(incident)
    return detail


@router.post(
    "/{incident_id}/investigate",
    response_model=InvestigationReport,
    summary="Run the investigation graph over this incident (responder+)",
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def investigate(
    incident_id: uuid.UUID,
    principal: Principal = Depends(require_min_role(OrgRole.RESPONDER)),
    service: IncidentService = Depends(get_incident_service),
) -> InvestigationReport:
    # The graph runs over the incident's service; it never mutates the incident
    # itself, the service below applies only transitions the state machine allows.
    investigation = InvestigationService(service.session, service.organization_id)
    _incident, report = investigation.investigate(incident_id, actor_id=principal.user_id)
    return report
