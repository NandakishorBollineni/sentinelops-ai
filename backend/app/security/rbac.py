"""Role checks.

Roles are ordered (viewer < responder < admin < owner). A route states the
minimum role it needs; nothing in the codebase compares role strings inline, so
a policy change happens in one place.
"""

from __future__ import annotations

from app.core.exceptions import PermissionDeniedError
from app.models.enums import OrgRole


def role_at_least(role: OrgRole | str | None, minimum: OrgRole) -> bool:
    if role is None:
        return False
    try:
        current = role if isinstance(role, OrgRole) else OrgRole(str(role))
    except ValueError:
        return False
    return current.rank >= minimum.rank


def require_role(role: OrgRole | str | None, minimum: OrgRole) -> OrgRole:
    if not role_at_least(role, minimum):
        raise PermissionDeniedError(
            f"This action requires the {minimum.value} role or higher.",
            details={"required_role": minimum.value},
        )
    return role if isinstance(role, OrgRole) else OrgRole(str(role))
