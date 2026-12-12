from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import Principal, require_min_role, require_org_principal
from app.db.session import get_db
from app.models.enums import OrgRole
from app.repositories.organization_repository import OrganizationRepository
from app.repositories.user_repository import UserRepository
from app.schemas.organization import MemberOut, OrganizationOut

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
