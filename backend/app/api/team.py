from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from ..models import User
from ..schemas import UserOut
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1", tags=["team"])


@router.get("/team", response_model=list[UserOut])
def list_team(auth: Auth, db: Db) -> list[UserOut]:
    auth.require("manage_team")
    users = (
        db.execute(select(User).where(User.tenant_id == auth.tenant_id).order_by(User.name))
        .scalars()
        .all()
    )
    return [UserOut.model_validate(user) for user in users]
