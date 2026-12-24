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

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASSWORD = "demo-password"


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
