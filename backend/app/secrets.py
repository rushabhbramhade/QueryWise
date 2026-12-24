from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings


class SecretStore:
    """Encrypts source credentials at rest. Only opaque references are persisted."""

    PREFIX = "enc:v1:"

    @staticmethod
    def _fernet() -> Fernet:
        settings = get_settings()
        key = base64.urlsafe_b64encode(
            hashlib.sha256(f"querywise-secret-store:{settings.secret_key}".encode()).digest()
        )
        return Fernet(key)

    @classmethod
    def put(cls, value: str) -> str:
        token = cls._fernet().encrypt(value.encode()).decode()
        return f"{cls.PREFIX}{token}"

    @classmethod
    def get(cls, reference: str) -> str | None:
        if not reference.startswith(cls.PREFIX):
            return None
        try:
            return cls._fernet().decrypt(reference.removeprefix(cls.PREFIX).encode()).decode()
        except InvalidToken:
            return None
