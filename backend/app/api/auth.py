from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from .. import audit
from ..config import get_settings
from ..models import Tenant, User
from ..schemas import LoginRequest, SessionOut, TenantOut, UserOut
from ..security import ROLE_PERMISSIONS, Auth, Db, create_session_token, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_failed_logins: dict[str, int] = {}
MAX_FAILURES = 5


@router.post("/login", response_model=SessionOut)
def login(payload: LoginRequest, db: Db) -> SessionOut:
    if not get_settings().allow_dev_login:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PASSWORD_LOGIN_DISABLED",
                "message": "Password sign-in is disabled in this environment. Use your identity provider.",
            },
        )
    email = payload.email.strip().lower()
    if _failed_logins.get(email, 0) >= MAX_FAILURES:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "TOO_MANY_ATTEMPTS", "message": "Too many attempts. Try again later."},
        )
    user = db.execute(select(User).where(User.email == email)).scalars().first()
    if user is None or not verify_password(payload.password, user.password_hash):
        _failed_logins[email] = _failed_logins.get(email, 0) + 1
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_CREDENTIALS", "message": "Email or password is incorrect."},
        )
    _failed_logins.pop(email, None)
    user.last_login_at = datetime.now(UTC)
    db.commit()
    tenant = db.get(Tenant, user.tenant_id)
    audit.record(db, None, "auth.login", "user", user.id, tenant_id=user.tenant_id)
    db.commit()
    return SessionOut(
        token=create_session_token(user.id, user.tenant_id),
        user=UserOut.model_validate(user),
        tenant=TenantOut.model_validate(tenant),
        permissions=sorted(ROLE_PERMISSIONS[user.role]),
    )


@router.get("/me", response_model=SessionOut)
def me(auth: Auth) -> SessionOut:
    return SessionOut(
        token="",
        user=UserOut.model_validate(auth.user),
        tenant=TenantOut.model_validate(auth.tenant),
        permissions=sorted(auth.permissions),
    )
