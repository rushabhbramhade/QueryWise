from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from sqlalchemy import select

from .. import audit
from ..engine.orchestrator import (
    cancel_query,
    run_pipeline,
    start_query,
    submit_clarification,
)
from ..models import DataSource, QueryRequest, User
from ..schemas import (
    ClarificationAnswer,
    QueryCreate,
    QueryOut,
    QuerySummary,
)
from ..security import Auth, Db
from ..serializers import query_out, query_summary

router = APIRouter(prefix="/api/v1", tags=["queries"])


@router.post("/queries", response_model=QueryOut)
async def create_query(
    payload: QueryCreate,
    auth: Auth,
    db: Db,
    background: BackgroundTasks,
    wait: bool = Query(default=False),
) -> QueryOut:
    auth.require("query")
    try:
        query = start_query(db, auth, payload.question, payload.conversation_id, payload.source_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "CONVERSATION_NOT_FOUND", "message": str(exc)},
        ) from exc

    audit.record(
        db,
        auth,
        "query.received",
        "query",
        query.id,
        detail={"source_id": payload.source_id, "conversation_id": payload.conversation_id},
        correlation_id=query.correlation_id,
    )
    db.commit()

    if wait:
        await run_pipeline(query.id)
        db.expire_all()
        query = db.get(QueryRequest, query.id)
    else:
        background.add_task(run_pipeline, query.id)
    return query_out(db, auth, query)


@router.get("/queries/{query_id}", response_model=QueryOut)
def get_query(query_id: str, auth: Auth, db: Db) -> QueryOut:
    query = _get_query(db, auth, query_id)
    return query_out(db, auth, query)


@router.post("/queries/{query_id}/clarifications", response_model=QueryOut)
async def answer_clarification(query_id: str, payload: ClarificationAnswer, auth: Auth, db: Db) -> QueryOut:
    try:
        query = await submit_clarification(db, auth, query_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "CLARIFICATION_NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_ANSWER", "message": str(exc)}) from exc
    return query_out(db, auth, query)


@router.post("/queries/{query_id}/cancel", response_model=QueryOut)
def cancel(query_id: str, auth: Auth, db: Db) -> QueryOut:
    try:
        query = cancel_query(db, auth, query_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "QUERY_NOT_FOUND", "message": str(exc)}) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail={"code": "QUERY_ALREADY_RUNNING", "message": str(exc)}) from exc
    return query_out(db, auth, query)


@router.get("/history", response_model=list[QuerySummary])
def history(
    auth: Auth,
    db: Db,
    limit: int = Query(default=25, le=100),
    offset: int = Query(default=0, ge=0),
    state: str | None = None,
    search: str | None = None,
) -> list[QuerySummary]:
    query = select(QueryRequest).where(QueryRequest.tenant_id == auth.tenant_id)
    if state:
        query = query.where(QueryRequest.state == state)
    if search:
        query = query.where(QueryRequest.question.ilike(f"%{search}%"))
    rows = db.execute(query.order_by(QueryRequest.created_at.desc()).limit(limit).offset(offset)).scalars().all()
    sources = {
        source.id: source.name
        for source in db.execute(select(DataSource).where(DataSource.tenant_id == auth.tenant_id)).scalars()
    }
    users = {user.id: user.name for user in db.execute(select(User).where(User.tenant_id == auth.tenant_id)).scalars()}
    return [query_summary(db, row, sources.get(row.source_id), users.get(row.user_id)) for row in rows]


def _get_query(db: Db, auth: Auth, query_id: str) -> QueryRequest:
    query = db.get(QueryRequest, query_id)
    if query is None or query.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "QUERY_NOT_FOUND", "message": "Query not found."})
    return query
