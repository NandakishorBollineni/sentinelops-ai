from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import Principal, require_min_role, require_org_principal
from app.db.session import get_db
from app.models.enums import OrgRole
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.user_repository import UserRepository
from app.schemas.alert import WebhookConfig
from app.schemas.organization import MemberOut, OrganizationOut
from app.security.webhooks import (
    ORGANIZATION_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    derive_org_secret,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/current", response_model=OrganizationOut, summary="The organization this token is scoped to")
def current(principal: Principal = Depends(require_org_principal)) -> OrganizationOut:
    return OrganizationOut.model_validate(principal.organization)


@router.get(
    "/current/members",
    response_model=list[MemberOut],
    summary="Members of the current organization (admin+)",
)
def members(
    principal: Principal = Depends(require_min_role(OrgRole.ADMIN)),
    session: Session = Depends(get_db),
) -> list[MemberOut]:
    repo = OrganizationRepository(session)
    users = UserRepository(session)
    out: list[MemberOut] = []
    for membership in repo.members(principal.organization_id):
        user = users.get(membership.user_id)
        out.append(
            MemberOut(
                id=membership.id,
                user_id=membership.user_id,
                role=membership.role,
                created_at=membership.created_at,
                email=user.email if user else None,
                full_name=user.full_name if user else None,
            )
        )
    return out


@router.get(
    "/current/webhook-config",
    response_model=WebhookConfig,
    summary="Webhook endpoint and signing secret for this organization (admin+)",
)
def webhook_config(
    principal: Principal = Depends(require_min_role(OrgRole.ADMIN)),
) -> WebhookConfig:
    secret = derive_org_secret(principal.organization_id)
    slug = principal.organization.slug if principal.organization else ""
    example = (
        "BODY='{\"title\":\"checkout 500s\",\"severity\":\"sev2\",\"service_ref\":\"checkout-api\"}'; "
        "TS=$(date +%s); "
        f"SIG=$(printf '%s.%s' \"$TS\" \"$BODY\" | openssl dgst -sha256 -hmac {secret} | awk '{{print $2}}'); "
        f"curl -X POST http://localhost:8000/api/v1/webhooks/generic "
        f"-H '{ORGANIZATION_HEADER}: {slug}' -H '{TIMESTAMP_HEADER}: '$TS "
        f"-H '{SIGNATURE_HEADER}: sha256='$SIG -H 'Content-Type: application/json' -d \"$BODY\""
    )
    return WebhookConfig(
        organization_slug=slug,
        endpoint="/api/v1/webhooks/{cloudwatch|prometheus|generic}",
        secret=secret,
        signature_header=SIGNATURE_HEADER,
        timestamp_header=TIMESTAMP_HEADER,
        organization_header=ORGANIZATION_HEADER,
        example_curl=example,
        rotation_note=(
            "Derived from the platform master secret and this organization id, so rotating "
            "the master secret rotates every organization's webhook secret at once."
        ),
    )
