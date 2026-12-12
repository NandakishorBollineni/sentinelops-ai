from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt
from tests.conftest import PASSWORD, add_member, auth, register

from app.core.config import get_settings
from app.models.enums import OrgRole
from app.security.tokens import create_access_token


def test_register_creates_user_organization_and_owner_membership(client):
    body = register(client, email="founder@example.com", org="Northwind SRE")
    assert body["token_type"] == "bearer"
    assert body["role"] == "owner"
    assert body["organization_id"]

    me = client.get("/api/v1/auth/me", headers=auth(body["access_token"]))
    assert me.status_code == 200
    payload = me.json()
    assert payload["user"]["email"] == "founder@example.com"
    assert payload["active_role"] == "owner"
    assert payload["memberships"][0]["organization_name"] == "Northwind SRE"


def test_password_hash_is_never_returned(client):
    body = register(client)
    me = client.get("/api/v1/auth/me", headers=auth(body["access_token"])).json()
    serialized = str(me).lower()
    assert "hashed_password" not in serialized
    assert "bcrypt" not in serialized


def test_duplicate_email_is_rejected(client):
    register(client, email="dup@example.com")
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "DUP@example.com",
            "full_name": "Someone Else",
            "password": PASSWORD,
            "organization_name": "Another Org",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_weak_passwords_are_rejected(client):
    for password in ["short1A", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"]:
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"weak-{uuid.uuid4().hex[:6]}@example.com",
                "full_name": "Weak",
                "password": password,
                "organization_name": "Weak Org",
            },
        )
        assert response.status_code == 422, password
        assert response.json()["error"]["code"] == "validation_error"


def test_login_returns_token_and_membership(client):
    registered = register(client, email="login@example.com", org="Login Org")
    response = client.post(
        "/api/v1/auth/login", json={"email": "login@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["organization_id"] == registered["organization_id"]


def test_wrong_password_and_unknown_email_are_indistinguishable(client):
    register(client, email="known@example.com")
    wrong = client.post("/api/v1/auth/login", json={"email": "known@example.com", "password": "WrongPass123"})
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "WrongPass123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_missing_token_is_401_with_error_envelope(client):
    response = client.get("/api/v1/incidents")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "authentication_error"
    assert body["error"]["request_id"]


def test_malformed_token_is_401(client):
    response = client.get("/api/v1/incidents", headers=auth("not-a-jwt"))
    assert response.status_code == 401


def test_expired_token_is_401(client):
    body = register(client)
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    expired, _ = create_access_token(
        user_id=uuid.UUID(claims["sub"]),
        organization_id=uuid.UUID(body["organization_id"]),
        role="owner",
        ttl_minutes=-60,
    )
    response = client.get("/api/v1/auth/me", headers=auth(expired))
    assert response.status_code == 401
    assert "expired" in response.json()["error"]["message"].lower()


def test_token_signed_with_another_secret_is_401(client):
    body = register(client)
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "org": body["organization_id"],
            "role": "owner",
            "typ": "access",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
        },
        "a-different-secret-entirely",
        algorithm="HS256",
    )
    response = client.get("/api/v1/auth/me", headers=auth(forged))
    assert response.status_code == 401


def test_switching_to_an_organization_you_do_not_belong_to_is_404(client):
    owner_a = register(client, email="a@example.com", org="Org A")
    register(client, email="b@example.com", org="Org B")
    login_b = client.post("/api/v1/auth/login", json={"email": "b@example.com", "password": PASSWORD}).json()
    response = client.post(
        "/api/v1/auth/organization",
        json={"organization_id": owner_a["organization_id"]},
        headers=auth(login_b["access_token"]),
    )
    assert response.status_code == 404


def test_switching_organizations_changes_the_tenant_scope(client, session):
    a = register(client, email="multi@example.com", org="Multi A")
    b = register(client, email="other@example.com", org="Multi B")
    add_member(
        session,
        organization_id=uuid.UUID(b["organization_id"]),
        email="multi@example.com",
        role=OrgRole.VIEWER,
    )
    switched = client.post(
        "/api/v1/auth/organization",
        json={"organization_id": b["organization_id"]},
        headers=auth(a["access_token"]),
    )
    assert switched.status_code == 200
    token = switched.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=auth(token)).json()
    assert me["active_organization_id"] == b["organization_id"]
    assert me["active_role"] == "viewer"


def test_viewer_cannot_create_incidents(client, session):
    a = register(client, email="owner@example.com", org="Role Org")
    register(client, email="viewer@example.com", org="Viewer Own Org")
    add_member(
        session,
        organization_id=uuid.UUID(a["organization_id"]),
        email="viewer@example.com",
        role=OrgRole.VIEWER,
    )
    login = client.post("/api/v1/auth/login", json={"email": "viewer@example.com", "password": PASSWORD}).json()
    switched = client.post(
        "/api/v1/auth/organization",
        json={"organization_id": a["organization_id"]},
        headers=auth(login["access_token"]),
    ).json()
    response = client.post(
        "/api/v1/incidents",
        json={"title": "Viewer attempt", "severity": "sev3"},
        headers=auth(switched["access_token"]),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_removed_membership_stops_working_before_token_expires(client, session):
    a = register(client, email="leaver@example.com", org="Leaver Org")
    org_id = a["organization_id"]
    from app.models.organization import OrganizationMember

    membership = (
        session.query(OrganizationMember)
        .filter(OrganizationMember.organization_id == uuid.UUID(org_id))
        .one()
    )
    session.delete(membership)
    session.commit()

    response = client.get("/api/v1/incidents", headers=auth(a["access_token"]))
    assert response.status_code == 403
    assert "no longer have access" in response.json()["error"]["message"]
