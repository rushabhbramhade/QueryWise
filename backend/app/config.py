from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "QueryWise"
    environment: str = "development"

    # Application database. SQLite for local development; point at PostgreSQL in deployed envs.
    database_url: str = f"sqlite:///{BACKEND_DIR / 'var' / 'querywise.db'}"
    storage_dir: Path = BACKEND_DIR / "var" / "storage"
    demo_source_path: Path = BACKEND_DIR / "var" / "demo" / "commerce.db"

    # Session token signing. MUST be overridden outside local development.
    secret_key: str = "dev-only-insecure-secret-change-me"
    session_ttl_seconds: int = 60 * 60 * 12
    allow_dev_login: bool = True

    # Execution policy
    max_rows: int = 500
    statement_timeout_ms: int = 5000
    max_sql_bytes: int = 20_000

    # Interpretation provider. Any OpenAI-compatible endpoint works; the rules engine
    # remains the fallback and the authority for denials.
    llm_provider: str = "nvidia"
    llm_api_key: str | None = None
    llm_base_url: str = "https://integrate.api.nvidia.com/v1"
    llm_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    llm_timeout_seconds: float = 60.0
    llm_max_tokens: int = 3000
    prompt_version: str = "intent-v2"

    frontend_dist: Path | None = REPO_DIR / "frontend" / "dist"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("llm_api_key", mode="before")
    @classmethod
    def _blank_api_key_is_unset(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("frontend_dist", mode="before")
    @classmethod
    def _blank_dist_disables_static(cls, value: str | Path | None) -> str | Path | None:
        return value or None

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def is_sqlite_app_db(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    settings.demo_source_path.parent.mkdir(parents=True, exist_ok=True)
    if settings.is_sqlite_app_db:
        Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return settings
