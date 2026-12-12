from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import OrgRole
from app.models.organization import Organization, OrganizationMember
from app.models.user import User


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return (slug or "org")[:64]


class OrganizationRepository:
    """Organizations and their membership rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_with_owner(
        self, *, name: str, owner: User, role: OrgRole = OrgRole.OWNER
    ) -> Organization:
        base = slugify(name)
        slug = base
        suffix = 2
        while self.session.execute(
            select(Organization.id).where(Organization.slug == slug)
        ).scalar_one_or_none():
            slug = f"{base}-{suffix}"
            suffix += 1
        org = Organization(name=name.strip(), slug=slug)
        self.session.add(org)
        self.session.flush()
        self.session.add(OrganizationMember(organization_id=org.id, user_id=owner.id, role=role))
        self.session.flush()
        return org

    def get(self, organization_id: uuid.UUID) -> Organization | None:
        return self.session.get(Organization, organization_id)

    def get_by_slug(self, slug: str) -> Organization | None:
        stmt = select(Organization).where(Organization.slug == slug.strip().lower())
        return self.session.execute(stmt).scalar_one_or_none()

    def members(self, organization_id: uuid.UUID) -> list[OrganizationMember]:
        stmt = (
            select(OrganizationMember)
            .where(OrganizationMember.organization_id == organization_id)
            .order_by(OrganizationMember.created_at)
        )
        return list(self.session.execute(stmt).scalars().all())
