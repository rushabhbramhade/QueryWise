from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent
from .security import AuthContext


def record(
    db: Session,
    auth: AuthContext | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    outcome: str = "success",
    detail: dict[str, Any] | None = None,
    tenant_id: str | None = None,
    correlation_id: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        tenant_id=auth.tenant_id if auth else tenant_id,
        actor_id=auth.user.id if auth else None,
        actor_email=auth.user.email if auth else None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        detail=detail or {},
        correlation_id=correlation_id,
    )
    db.add(event)
    return event
