from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.enums import OrgRole
from app.schemas.common import ORMModel


class OrganizationOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime


class MemberOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID
    role: OrgRole
    created_at: datetime
    email: str | None = None
    full_name: str | None = None


class MemberInviteRequest(BaseModel):
    """Not implemented in Phase 2 (invites need email delivery). Schema is here
    so the API contract is visible; the route returns 501 until Phase 9."""

    email: EmailStr
    role: OrgRole = Field(default=OrgRole.VIEWER)
