"""Request dependencies: the auth chain and repository construction.

Order of checks on every tenant request:
  1. Bearer token present and valid (signature, expiry, type).
  2. User exists and is active.
  3. Token names an organization.
  4. That membership still exists in the database and still holds the role.
Step 4 is why a revoked membership stops working before the token expires.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, AuthenticationError, PermissionDeniedError
from app.db.session import get_db
from app.models.enums import OrgRole
from app.models.organization import Organization, OrganizationMember
from app.models.user import User
from app.repositories.alert_repository import AlertRepository
from app.repositories.audit_repository import AuditRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.service_repository import ServiceRepository
from app.repositories.user_repository import UserRepository
from app.security.rbac import require_role
from app.security.tokens import TokenClaims, decode_access_token
from app.services.auth_service import AuthService
from app.services.incident_service import IncidentService

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token")


class OrganizationRequiredError(AppError):
    status_code = 400
    code = "organization_required"
    message = "Select an organization first."


@dataclass(frozen=True)
class Principal:
    """The authenticated caller, already resolved against the database."""

    user: User
    organization_id: uuid.UUID | None
    organization: Organization | None
    membership: OrganizationMember | None
    role: OrgRole | None
    token: TokenClaims

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    def require(self, minimum: OrgRole) -> OrgRole:
        return require_role(self.role, minimum)


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else None)
    return ip, request.headers.get("user-agent")


def get_token_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> TokenClaims:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Sign in to continue.")
    if credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Unsupported authorization scheme.")
    return decode_access_token(credentials.credentials)


def get_principal(
    claims: TokenClaims = Depends(get_token_claims),
    session: Session = Depends(get_db),
) -> Principal:
    users = UserRepository(session)
    user = users.get(claims.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("This account is no longer active.")

    organization: Organization | None = None
    membership: OrganizationMember | None = None
    role: OrgRole | None = None
    if claims.organization_id is not None:
        membership = users.membership(user.id, claims.organization_id)
        if membership is None:
            raise PermissionDeniedError(
                "You no longer have access to that organization.",
                details={"organization_id": str(claims.organization_id)},
            )
        organization = OrganizationRepository(session).get(claims.organization_id)
        role = membership.role

    return Principal(
        user=user,
        organization_id=claims.organization_id,
        organization=organization,
        membership=membership,
        role=role,
        token=claims,
    )


def require_org_principal(principal: Principal = Depends(get_principal)) -> Principal:
    if principal.organization_id is None or principal.organization is None:
        raise OrganizationRequiredError()
    return principal


def require_min_role(minimum: OrgRole):
    def _dependency(principal: Principal = Depends(require_org_principal)) -> Principal:
        principal.require(minimum)
        return principal

    return _dependency


# --- repositories / services ------------------------------------------
def get_auth_service(session: Session = Depends(get_db)) -> AuthService:
    return AuthService(session)


def get_incident_service(
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> IncidentService:
    return IncidentService(session, principal.organization_id)  # type: ignore[arg-type]


def get_incident_repo(
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> IncidentRepository:
    return IncidentRepository(session, principal.organization_id)


def get_service_repo(
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> ServiceRepository:
    return ServiceRepository(session, principal.organization_id)


def get_audit_repo(
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> AuditRepository:
    return AuditRepository(session, principal.organization_id)


def get_alert_repo(
    principal: Principal = Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> AlertRepository:
    return AlertRepository(session, principal.organization_id)
