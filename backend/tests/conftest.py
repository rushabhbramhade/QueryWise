from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp(prefix="querywise-tests-"))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ["DATABASE_URL"] = f"sqlite:///{TMP / 'app.db'}"
os.environ["STORAGE_DIR"] = str(TMP / "storage")
os.environ["DEMO_SOURCE_PATH"] = str(TMP / "demo" / "commerce.db")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["ALLOW_DEV_LOGIN"] = "true"
os.environ["MAX_ROWS"] = "50"
# Tests never call a live provider: interpretation is mocked per test.
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_PROVIDER"] = "nvidia"
os.environ["LLM_MODEL"] = "nvidia/nemotron-3.5-super-vl-120b-a12b"
os.environ["LLM_BASE_URL"] = "https://integrate.api.nvidia.com/v1"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASSWORD = "demo-password"


@pytest.fixture(autouse=True)
def _clear_interpretation_cache():
    """Model proposals are cached in-process; every test starts from a cold cache."""
    from app.engine.nlu import clear_cache

    clear_cache()
    yield
    clear_cache()


@pytest.fixture
def db_session():
    """A direct session for tests that must change catalog state and restore it."""
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def relationships_restored(db_session):
    """Snapshot relationship approvals and restore them, so one test cannot leak into another."""
    from app.models import Relationship

    snapshot = {
        relationship.id: relationship.approval_status
        for relationship in db_session.query(Relationship).all()
    }
    yield db_session
    for relationship in db_session.query(Relationship).all():
        relationship.approval_status = snapshot.get(relationship.id, relationship.approval_status)
    db_session.commit()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture(scope="session")
def owner(client):
    return login(client, "ada@acme.test")


@pytest.fixture(scope="session")
def analyst(client):
    return login(client, "milo@acme.test")


@pytest.fixture(scope="session")
def business_user(client):
    return login(client, "bea@acme.test")


@pytest.fixture(scope="session")
def other_tenant(client):
    return login(client, "gary@globex.test")


def ask(client: TestClient, headers: dict[str, str], question: str) -> dict:
    response = client.post(
        "/api/v1/queries?wait=true",
        json={"question": question},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()
