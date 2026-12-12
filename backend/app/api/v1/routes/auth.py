from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_auth_service, get_principal, _client_meta
from app.db.session import get_db
from app.models.organization import Organization
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    MeResponse,
    MembershipSummary,
    RegisterRequest,
    SwitchOrganizationRequest,
    TokenResponse,
    UserProfile,
)
from app.schemas.common import ErrorResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account and its first organization",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def register(
    payload: RegisterRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    ip, user_agent = _client_meta(request)
    user, org, membership, token, expires_in = service.register(
        email=str(payload.email),
        full_name=payload.full_name,
        password=payload.password,
        organization_name=payload.organization_name,
        ip_address=ip,
        user_agent=user_agent,
    )
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        organization_id=org.id,
        role=membership.role.value,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange email and password for an access token",
    responses={401: {"model": ErrorResponse}},
)
def login(
    payload: LoginRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    ip, user_agent = _client_meta(request)
    _user, memberships, token, expires_in = service.authenticate(
        email=str(payload.email), password=payload.password, ip_address=ip, user_agent=user_agent
    )
    active_org, active_membership = memberships[0] if memberships else (None, None)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        organization_id=active_org.id if active_org else None,
        role=active_membership.role.value if active_membership else None,
    )


@router.post(
    "/organization",
    response_model=TokenResponse,
    summary="Exchange the current token for one scoped to another organization",
    responses={404: {"model": ErrorResponse}},
)
def switch_organization(
    payload: SwitchOrganizationRequest,
    principal: Principal = Depends(get_principal),
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    token, expires_in, role = service.issue_token_for_organization(
        user=principal.user, organization_id=payload.organization_id
    )
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        organization_id=payload.organization_id,
        role=role.value,
    )


@router.get("/me", response_model=MeResponse, summary="The signed-in user and their organizations")
def me(
    principal: Principal = Depends(get_principal),
    service: AuthService = Depends(get_auth_service),
) -> MeResponse:
    memberships = [
        MembershipSummary(
            organization_id=org.id,
            organization_name=org.name,
            organization_slug=org.slug,
            role=membership.role.value,
        )
        for org, membership in service.memberships_for(principal.user)
    ]
    return MeResponse(
        user=UserProfile.model_validate(principal.user),
        memberships=memberships,
        active_organization_id=principal.organization_id,
        active_role=principal.role.value if principal.role else None,
    )
