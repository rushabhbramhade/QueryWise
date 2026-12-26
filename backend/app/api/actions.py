from __future__ import annotations

import hashlib
import secrets

from fastapi import APIRouter, HTTPException, Query

from ..engine import actions as engine
from ..schemas import ActionConfirmIn, ActionOut, ActionPreviewIn
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1/actions", tags=["actions"])


def _raise(exc: engine.ActionError):
    raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/previews", response_model=ActionOut, status_code=201)
def create_preview(payload: ActionPreviewIn, auth: Auth, db: Db) -> ActionOut:
    try:
        action, token = engine.preview(
            db,
            auth,
            source_id=payload.source_id,
            object_name=payload.object,
            operation=payload.operation,
            key=payload.key,
            values=payload.values,
        )
    except engine.ActionError as exc:
        _raise(exc)
    return engine.action_out(action, token)


@router.get("", response_model=list[ActionOut])
def list_actions(auth: Auth, db: Db, limit: int = Query(default=50, ge=1, le=200)) -> list[ActionOut]:
    return [engine.action_out(action) for action in engine.list_actions(db, auth, limit)]


@router.get("/{action_id}", response_model=ActionOut)
def get_action(action_id: str, auth: Auth, db: Db) -> ActionOut:
    action = db.get(engine.ActionRequest, action_id)
    if action is None or action.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "ACTION_NOT_FOUND", "message": "Action not found."})
    return engine.action_out(action)


@router.get("/{action_id}/token")
def action_token(action_id: str, auth: Auth, db: Db) -> dict:
    """Issue a confirmation token just in time. Only the creator, only while the preview is live."""
    action = db.get(engine.ActionRequest, action_id)
    if action is None or action.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "ACTION_NOT_FOUND", "message": "Action not found."})
    if action.user_id != auth.user.id:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "Only the person who previewed this action can confirm it."},
        )
    if action.status != "PREVIEW":
        raise HTTPException(
            status_code=409,
            detail={"code": "ACTION_NOT_PENDING", "message": f"This action is already {action.status.lower()}."},
        )
    token = secrets.token_urlsafe(24)
    action.token_hash = hashlib.sha256(token.encode()).hexdigest()
    db.commit()
    return {"token": token, "expires_at": engine._as_utc(action.expires_at)}


@router.post("/{action_id}/confirm", response_model=ActionOut)
def confirm_action(action_id: str, payload: ActionConfirmIn, auth: Auth, db: Db) -> ActionOut:
    try:
        action = engine.confirm(db, auth, action_id, payload.token, payload.confirm_text)
    except engine.ActionError as exc:
        _raise(exc)
    return engine.action_out(action)


@router.post("/{action_id}/cancel", response_model=ActionOut)
def cancel_action(action_id: str, auth: Auth, db: Db) -> ActionOut:
    try:
        action = engine.cancel(db, auth, action_id)
    except engine.ActionError as exc:
        _raise(exc)
    return engine.action_out(action)


@router.post("/{action_id}/undo", response_model=ActionOut)
def undo_action(action_id: str, auth: Auth, db: Db) -> ActionOut:
    try:
        action = engine.undo(db, auth, action_id)
    except engine.ActionError as exc:
        _raise(exc)
    return engine.action_out(action)
