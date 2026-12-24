from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from ..models import Conversation
from ..schemas import ConversationOut, ConversationSummary
from ..security import Auth, Db
from ..serializers import conversation_out, conversation_summary

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationSummary])
def list_conversations(auth: Auth, db: Db, limit: int = Query(default=30, le=100)) -> list[ConversationSummary]:
    query = select(Conversation).where(Conversation.tenant_id == auth.tenant_id)
    if not auth.can("view_audit"):
        query = query.where(Conversation.user_id == auth.user.id)
    rows = db.execute(query.order_by(Conversation.updated_at.desc()).limit(limit)).scalars().all()
    return [conversation_summary(row) for row in rows]


@router.get("/{conversation_id}", response_model=ConversationOut)
def get_conversation(conversation_id: str, auth: Auth, db: Db) -> ConversationOut:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.tenant_id != auth.tenant_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": "Conversation not found."},
        )
    if conversation.user_id != auth.user.id and not auth.can("view_audit"):
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "This conversation belongs to another user."},
        )
    return conversation_out(db, conversation)
