from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.api import auth as auth_module
from app.config import Settings
from app.engine.guard import validate_sql


def test_blank_optional_values_are_unset():
    settings = Settings(_env_file=None, llm_api_key="", frontend_dist="")

    assert settings.llm_api_key is None
    assert settings.frontend_dist is None


def test_env_file_example_documents_every_setting():
    example = Path(".env.example").read_text(encoding="utf-8")
    keys = {
        line.split("=", 1)[0].strip().lower()
        for line in example.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    }

    assert keys == set(Settings.model_fields)


def test_cors_origins_parse_from_json(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["https://app.example.com"]


def test_guard_rejects_sql_over_configured_byte_limit():
    objects = {
        "orders": SimpleNamespace(
            name="orders",
            schema_name="main",
            columns=[SimpleNamespace(name="id", is_excluded=False, sensitivity="none")],
        )
    }
    sql = "SELECT id FROM orders"

    result = validate_sql(sql, "sqlite", objects, max_rows=10, max_bytes=8)

    assert not result.ok
    assert result.code == "SQL_TOO_LARGE"


def test_login_is_disabled_when_dev_login_is_off(client, monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: SimpleNamespace(allow_dev_login=False))

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ada@acme.test", "password": "demo-password"},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "PASSWORD_LOGIN_DISABLED"
