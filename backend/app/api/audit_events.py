from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from ..models import AuditEvent
from ..schemas import AuditEventOut
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1/audit-events", tags=["audit"])


@router.get("", response_model=list[AuditEventOut])
def list_events(
    auth: Auth,
    db: Db,
    limit: int = Query(default=50, le=200),
    action: str | None = None,
) -> list[AuditEventOut]:
    auth.require("view_audit")
    query = select(AuditEvent).where(AuditEvent.tenant_id == auth.tenant_id)
    if action:
        query = query.where(AuditEvent.action == action)
    rows = db.execute(query.order_by(AuditEvent.created_at.desc()).limit(limit)).scalars().all()
    return [AuditEventOut.model_validate(row) for row in rows]
