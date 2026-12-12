from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization import OrganizationMember
from app.models.user import User


class UserRepository:
    """Users are global (not tenant-scoped); access to data is granted per org."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: uuid.UUID) -> User | None:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.strip().lower())
        return self.session.execute(stmt).scalar_one_or_none()

    def create(self, *, email: str, full_name: str, hashed_password: str) -> User:
        user = User(
            email=email.strip().lower(),
            full_name=full_name.strip(),
            hashed_password=hashed_password,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def memberships(self, user_id: uuid.UUID) -> list[OrganizationMember]:
        stmt = (
            select(OrganizationMember)
            .where(OrganizationMember.user_id == user_id)
            .order_by(OrganizationMember.created_at)
        )
        return list(self.session.execute(stmt).scalars().all())

    def membership(self, user_id: uuid.UUID, organization_id: uuid.UUID) -> OrganizationMember | None:
        stmt = select(OrganizationMember).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == organization_id,
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def touch_login(self, user: User) -> None:
        user.last_login_at = datetime.now(timezone.utc)
