from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Tenant, User

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "query",
        "export",
        "manage_sources",
        "manage_catalog",
        "view_audit",
        "inspect_sql",
        "manage_team",
        "write_data",
        "delete_data",
    },
    "admin": {
        "query",
        "export",
        "manage_sources",
        "manage_catalog",
        "view_audit",
        "inspect_sql",
        "write_data",
        "delete_data",
    },
    "analyst": {"query", "export", "inspect_sql", "write_data"},
    "business_user": {"query"},
}

# Scrypt parameters kept explicit so stored hashes remain verifiable.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${_SCRYPT_N}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, n, digest_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(
        password.encode(),
        salt=base64.b64decode(salt_b64),
        n=int(n),
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=32,
    )
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def create_session_token(user_id: str, tenant_id: str) -> str:
    settings = get_settings()
    payload = {
        "sub": user_id,
        "tid": tenant_id,
        "exp": int(time.time()) + settings.session_ttl_seconds,
        "nonce": secrets.token_hex(8),
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}"


def decode_session_token(token: str) -> dict:
    settings = get_settings()
    try:
        body, signature = token.split(".")
    except ValueError as exc:
        raise ValueError("malformed token") from exc
    expected = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        raise ValueError("bad signature")
    payload = json.loads(_unb64(body))
    if payload.get("exp", 0) < time.time():
        raise ValueError("expired token")
    return payload


@dataclass(frozen=True)
class AuthContext:
    user: User
    tenant: Tenant
    permissions: frozenset[str]

    @property
    def tenant_id(self) -> str:
        return self.tenant.id

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "FORBIDDEN", "message": "You do not have access to this action."},
            )

    def can(self, permission: str) -> bool:
        return permission in self.permissions


bearer = HTTPBearer(auto_error=False)


def get_auth(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "UNAUTHENTICATED", "message": "Sign in to continue."},
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = decode_session_token(credentials.credentials)
    except (ValueError, json.JSONDecodeError):
        raise unauthorized from None

    user = db.get(User, payload["sub"])
    if user is None or user.tenant_id != payload["tid"]:
        raise unauthorized
    tenant = db.get(Tenant, user.tenant_id)
    if tenant is None:
        raise unauthorized
    return AuthContext(user=user, tenant=tenant, permissions=frozenset(ROLE_PERMISSIONS[user.role]))


Auth = Annotated[AuthContext, Depends(get_auth)]
Db = Annotated[Session, Depends(get_db)]


def scoped(db: Session, model, auth: AuthContext, *criteria):
    """Select rows for the caller's tenant only. Every tenant-owned read goes through this."""
    return db.execute(select(model).where(model.tenant_id == auth.tenant_id, *criteria))
