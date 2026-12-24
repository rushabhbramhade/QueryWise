from __future__ import annotations

from fastapi import APIRouter

from ..schemas import OverviewOut
from ..security import Auth, Db
from ..serializers import overview

router = APIRouter(prefix="/api/v1", tags=["overview"])


@router.get("/overview", response_model=OverviewOut)
def get_overview(auth: Auth, db: Db) -> OverviewOut:
    return overview(db, auth)
