"""Test harness.

The environment is configured before the application package is imported, because
settings are read at import time and cached. Tests run against a real SQLite file
(the same engine the app uses), with bcrypt at cost 4 so registration is fast.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="sentinelops-tests-"))
TEST_DB_PATH = TEST_DB_DIR / "test.db"

os.environ["SENTINELOPS_ENVIRONMENT"] = "test"
os.environ["SENTINELOPS_DATABASE_URL"] = f"sqlite+pysqlite:///{TEST_DB_PATH}"
os.environ["SENTINELOPS_JWT_SECRET"] = "test-secret-0123456789abcdef0123456789abcdef"
os.environ["SENTINELOPS_BCRYPT_ROUNDS"] = "4"
os.environ["SENTINELOPS_LOG_LEVEL"] = "WARNING"
os.environ["SENTINELOPS_INFRASTRUCTURE_PROVIDER"] = "mock"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_engine, get_session_factory, reset_engine_cache  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402
from app.models.enums import OrgRole  # noqa: E402
from app.models.organization import OrganizationMember  # noqa: E402
from app.repositories.user_repository import UserRepository  # noqa: E402

PASSWORD = "CorrectHorse9"


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    reset_engine_cache()
    get_settings.cache_clear()
    engine = get_engine()
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    reset_engine_cache()


@pytest.fixture(autouse=True)
def _clean_tables(_schema) -> None:
    from app.integrations.infrastructure.factory import reset_provider_cache

    reset_provider_cache()
    yield
    engine = get_engine()
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    # The mock provider remembers which refs were remediated; that state must not
    # leak between tests, or verification would pass without an action.
    reset_provider_cache()


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def client(app) -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def session() -> Session:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


# --- helpers ---------------------------------------------------------
def register(client: TestClient, *, email: str | None = None, org: str = "Acme SRE") -> dict:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Test User",
            "password": PASSWORD,
            "organization_name": org,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    body["email"] = email
    return body


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def add_member(session: Session, *, organization_id: uuid.UUID, email: str, role: OrgRole) -> None:
    users = UserRepository(session)
    user = users.get_by_email(email)
    assert user is not None, f"user {email} must exist"
    session.add(OrganizationMember(organization_id=organization_id, user_id=user.id, role=role))
    session.commit()


def create_incident(client: TestClient, token: str, **overrides) -> dict:
    payload = {
        "title": "Checkout API returning 500s",
        "description": "Error rate climbed from 0.4% to 26% at 14:02 UTC.",
        "severity": "sev2",
        "source": "prometheus",
    }
    payload.update(overrides)
    response = client.post("/api/v1/incidents", json=payload, headers=auth(token))
    assert response.status_code == 201, response.text
    return response.json()
