"""Registration, login and organization switching.

A unit of work: the service owns commit/rollback, the route owns HTTP. Failures
raise the domain errors from app.core.exceptions so the handler shapes them.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.config import get_settings
from app.models.enums import OrgRole
from app.models.organization import Organization, OrganizationMember
from app.models.user import User
from app.repositories.audit_repository import AuditRepository, record_security_event
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.user_repository import UserRepository
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token

logger = logging.getLogger(__name__)


class AuthService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.organizations = OrganizationRepository(session)

    # -- registration -------------------------------------------------
    def register(
        self, *, email: str, full_name: str, password: str, organization_name: str,
        ip_address: str | None = None, user_agent: str | None = None,
    ) -> tuple[User, Organization, OrganizationMember, str, int]:
        normalized = email.strip().lower()
        if self.users.get_by_email(normalized):
            raise ConflictError(
                "An account with that email already exists.",
                details={"field": "email"},
            )
        user = self.users.create(
            email=normalized,
            full_name=full_name,
            hashed_password=hash_password(password),
        )
        org = self.organizations.create_with_owner(
            name=organization_name, owner=user, role=OrgRole.OWNER
        )
        membership = self.users.membership(user.id, org.id)
        assert membership is not None  # created by create_with_owner
        token, expires_in = create_access_token(
            user_id=user.id, organization_id=org.id, role=membership.role.value
        )
        AuditRepository(self.session, org.id).record(
            action="auth.registered",
            actor_user_id=user.id,
            resource_type="organization",
            resource_id=str(org.id),
            request_id=get_request_id(),
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.session.commit()
        return user, org, membership, token, expires_in

    # -- login --------------------------------------------------------
    def authenticate(
        self, *, email: str, password: str,
        ip_address: str | None = None, user_agent: str | None = None,
    ) -> tuple[User, list[tuple[Organization, OrganizationMember]], str, int]:
        normalized = email.strip().lower()
        user = self.users.get_by_email(normalized)
        # Same message and same work for unknown email and wrong password so the
        # endpoint cannot be used to enumerate accounts.
        if user is None or not verify_password(password, user.hashed_password):
            record_security_event(
                self.session,
                action="auth.login_failed",
                actor_user_id=user.id if user else None,
                outcome="failure",
                request_id=get_request_id(),
                ip_address=ip_address,
                user_agent=user_agent,
                context={"email_domain": normalized.split("@")[-1]},
            )
            self.session.commit()
            logger.info("login_failed", extra={"email_domain": normalized.split("@")[-1]})
            raise AuthenticationError("Email or password is incorrect.")

        if not user.is_active:
            raise PermissionDeniedError("This account is disabled.")

        memberships: list[tuple[Organization, OrganizationMember]] = []
        for membership in self.users.memberships(user.id):
            org = self.organizations.get(membership.organization_id)
            if org is not None:
                memberships.append((org, membership))

        active_org, active_membership = memberships[0] if memberships else (None, None)
        token, expires_in = create_access_token(
            user_id=user.id,
            organization_id=active_org.id if active_org else None,
            role=active_membership.role.value if active_membership else None,
        )
        self.users.touch_login(user)
        if active_org is not None:
            AuditRepository(self.session, active_org.id).record(
                action="auth.login",
                actor_user_id=user.id,
                resource_type="session",
                request_id=get_request_id(),
                ip_address=ip_address,
                user_agent=user_agent,
            )
        else:
            record_security_event(
                self.session,
                action="auth.login",
                actor_user_id=user.id,
                request_id=get_request_id(),
                ip_address=ip_address,
                user_agent=user_agent,
            )
        self.session.commit()
        return user, memberships, token, expires_in

    # -- org switching ------------------------------------------------
    def issue_token_for_organization(self, *, user: User, organization_id: uuid.UUID) -> tuple[str, int, OrgRole]:
        membership = self.users.membership(user.id, organization_id)
        if membership is None:
            # 404 rather than 403: membership in another tenant is not information
            # this endpoint should confirm.
            raise NotFoundError("Organization not found.", details={"id": str(organization_id)})
        org = self.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("Organization not found.", details={"id": str(organization_id)})
        token, expires_in = create_access_token(
            user_id=user.id, organization_id=org.id, role=membership.role.value
        )
        AuditRepository(self.session, org.id).record(
            action="auth.organization_selected",
            actor_user_id=user.id,
            resource_type="organization",
            resource_id=str(org.id),
            request_id=get_request_id(),
        )
        self.session.commit()
        return token, expires_in, membership.role

    # -- read helpers -------------------------------------------------
    def memberships_for(self, user: User) -> list[tuple[Organization, OrganizationMember]]:
        result: list[tuple[Organization, OrganizationMember]] = []
        for membership in self.users.memberships(user.id):
            org = self.organizations.get(membership.organization_id)
            if org is not None:
                result.append((org, membership))
        return result
