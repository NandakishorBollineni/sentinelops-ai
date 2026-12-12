from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel


class PasswordPolicyMixin(BaseModel):
    password: str = Field(min_length=10, max_length=72)

    @field_validator("password")
    @classmethod
    def _policy(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            # bcrypt silently truncates past 72 bytes; rejecting is honest.
            raise ValueError("password must be at most 72 bytes")
        if value.lower() == value or value.upper() == value:
            raise ValueError("password must mix upper and lower case letters")
        if not any(ch.isdigit() for ch in value):
            raise ValueError("password must contain at least one digit")
        return value


class RegisterRequest(PasswordPolicyMixin):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    organization_id: uuid.UUID | None = None
    role: str | None = None


class MembershipSummary(ORMModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: str


class UserProfile(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    last_login_at: datetime | None = None
    created_at: datetime


class MeResponse(BaseModel):
    user: UserProfile
    memberships: list[MembershipSummary]
    active_organization_id: uuid.UUID | None = None
    active_role: str | None = None


class SwitchOrganizationRequest(BaseModel):
    organization_id: uuid.UUID
