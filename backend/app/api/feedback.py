from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import audit
from ..models import Feedback, QueryRequest
from ..schemas import FeedbackIn, FeedbackOut
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackOut, status_code=201)
def submit_feedback(payload: FeedbackIn, auth: Auth, db: Db) -> FeedbackOut:
    query = db.get(QueryRequest, payload.query_id)
    if query is None or query.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "QUERY_NOT_FOUND", "message": "Query not found."})
    feedback = Feedback(
        tenant_id=auth.tenant_id,
        query_id=query.id,
        user_id=auth.user.id,
        verdict=payload.verdict,
        comment=payload.comment,
    )
    db.add(feedback)
    audit.record(
        db,
        auth,
        "feedback.submitted",
        "query",
        query.id,
        detail={"verdict": payload.verdict},
        correlation_id=query.correlation_id,
    )
    db.commit()
    return FeedbackOut.model_validate(feedback)
