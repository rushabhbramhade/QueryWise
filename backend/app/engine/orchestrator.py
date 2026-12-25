from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import get_settings
from ..connectors.base import ConnectorError, ErrorCategory
from ..connectors.base import QueryRequest as ConnectorQueryRequest
from ..connectors.registry import build_connector
from ..db import session_scope
from ..models import (
    Clarification,
    Conversation,
    DataSource,
    Message,
    QueryExecution,
    QueryRequest,
    Tenant,
    User,
    utcnow,
)
from ..schemas import ClarificationAnswer
from ..security import ROLE_PERMISSIONS, AuthContext
from .guard import validate_sql
from .intent import detect_intent
from .planner import build_plan
from .semantic import load_catalog, semantic_version
from .summarize import (
    freshness_label,
    limitations_for,
    summarize,
    validate_result,
)

logger = logging.getLogger("querywise.orchestrator")

FOLLOW_UP_CUES = ("it", "that", "same", "compare", "instead", "now", "those", "them")


def _now() -> datetime:
    return datetime.now(UTC)


def _touch(query: QueryRequest, db: Session, state: str, timings: dict[str, int], stage: str, started: float) -> None:
    timings[stage] = int((time.perf_counter() - started) * 1000)
    query.state = state
    db.commit()


def _auth_for(db: Session, query: QueryRequest) -> AuthContext:
    user = db.get(User, query.user_id)
    tenant = db.get(Tenant, query.tenant_id)
    if user is None or tenant is None:
        raise PermissionError("query owner no longer exists")
    return AuthContext(user=user, tenant=tenant, permissions=frozenset(ROLE_PERMISSIONS[user.role]))


def _resolve_source(db: Session, tenant_id: str, requested_id: str | None) -> DataSource | None:
    sources = (
        db.execute(select(DataSource).where(DataSource.tenant_id == tenant_id, DataSource.status == "connected"))
        .scalars()
        .all()
    )
    if requested_id:
        return next((source for source in sources if source.id == requested_id), None)
    return sources[0] if sources else None


def _conversation_context(db: Session, conversation_id: str | None) -> dict[str, Any]:
    if not conversation_id:
        return {}
    conversation = db.get(Conversation, conversation_id)
    return dict(conversation.context or {}) if conversation else {}


def _finish(
    db: Session, query: QueryRequest, state: str, answer: str, decision: str | None, timings: dict[str, int]
) -> None:
    query.state = state
    query.answer = answer
    query.decision = decision
    query.completed_at = utcnow()
    timings["total_ms"] = sum(value for key, value in timings.items() if key != "total_ms")
    query.latency_ms = timings
    db.commit()


def _assistant_message(db: Session, query: QueryRequest, content: str, payload: dict[str, Any]) -> None:
    if not query.conversation_id:
        return
    db.add(
        Message(
            tenant_id=query.tenant_id,
            conversation_id=query.conversation_id,
            role="assistant",
            content=content,
            payload=payload,
        )
    )


def start_query(
    db: Session,
    auth: AuthContext,
    question: str,
    conversation_id: str | None,
    source_id: str | None,
) -> QueryRequest:
    conversation = None
    if conversation_id:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None or conversation.tenant_id != auth.tenant_id:
            raise LookupError("conversation not found")
    if conversation is None:
        conversation = Conversation(
            tenant_id=auth.tenant_id,
            user_id=auth.user.id,
            title=question[:120],
        )
        db.add(conversation)
        db.flush()

    query = QueryRequest(
        tenant_id=auth.tenant_id,
        user_id=auth.user.id,
        conversation_id=conversation.id,
        source_id=source_id,
        question=question.strip(),
        state="RECEIVED",
    )
    db.add(query)
    db.add(
        Message(
            tenant_id=auth.tenant_id,
            conversation_id=conversation.id,
            role="user",
            content=question.strip(),
            payload={},
        )
    )
    db.commit()
    return query


async def run_pipeline(query_id: str) -> None:
    """Advance one query through the lifecycle. Model and SQL output are untrusted input."""
    settings = get_settings()
    timings: dict[str, int] = {}
    started = time.perf_counter()

    with session_scope() as db:
        query = db.get(QueryRequest, query_id)
        if query is None or query.state in {"DELIVERED", "CANCELLED"}:
            return
        try:
            auth = _auth_for(db, query)
        except PermissionError:
            return

        source = _resolve_source(db, query.tenant_id, query.source_id)
        if source is None:
            query.state = "DENIED"
            query.decision = "DENIED"
            query.error_code = "SOURCE_NOT_AVAILABLE"
            query.answer = (
                "No connected data source is available for this workspace. "
                "Ask an administrator to connect a source and approve its scope."
            )
            _finish(db, query, "DENIED", query.answer, "DENIED", timings)
            _assistant_message(db, query, query.answer, {"kind": "denied", "query_id": query.id})
            db.commit()
            return
        query.source_id = source.id
        _touch(query, db, "AUTHORIZED", timings, "authorize_ms", started)

        context_started = time.perf_counter()
        catalog = load_catalog(db, query.tenant_id, source)
        if not catalog.metrics:
            message = (
                "This source has no approved metrics yet, so I cannot answer questions about it. "
                "An administrator needs to approve metric definitions in the semantic catalog."
            )
            _finish(db, query, "UNSUPPORTED", message, "UNSUPPORTED", timings)
            _assistant_message(db, query, message, {"kind": "unsupported", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.unsupported",
                "query",
                query.id,
                detail={"reason": "no_metrics"},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return
        _touch(query, db, "CONTEXT_RETRIEVED", timings, "context_ms", context_started)

        intent_started = time.perf_counter()
        conversation_context = _conversation_context(db, query.conversation_id)
        resolved = dict(conversation_context.get("resolved", {}))
        outcome = detect_intent(query.question, catalog, resolved=resolved)
        inherited: dict[str, Any] = {}

        last_intent = conversation_context.get("last_intent")
        if (
            outcome.decision == "UNSUPPORTED"
            and last_intent
            and any(cue in query.question.lower().split() for cue in FOLLOW_UP_CUES)
        ):
            retry_resolved = {"metric_key": last_intent.get("metric_key")}
            outcome = detect_intent(query.question, catalog, resolved=retry_resolved)
            inherited = {
                "dimensions": last_intent.get("dimensions", []),
                "filters": last_intent.get("filters", {}),
            }

        query.decision = outcome.decision
        query.model_provider = "deterministic"
        query.model_name = "rules-v1"
        query.prompt_version = settings.prompt_version
        query.semantic_version = semantic_version(db, query.tenant_id, source.id)
        timings["intent_ms"] = int((time.perf_counter() - intent_started) * 1000)

        if outcome.decision == "AMBIGUOUS" and outcome.clarification:
            spec = outcome.clarification
            clarification = Clarification(
                tenant_id=query.tenant_id,
                query_id=query.id,
                prompt=spec.prompt,
                reason=spec.reason,
                options=[option.model_dump() for option in spec.options],
                status="pending",
            )
            db.add(clarification)
            query.state = "CLARIFICATION_REQUIRED"
            query.answer = spec.reason
            query.completed_at = None
            query.latency_ms = timings
            db.commit()
            _assistant_message(
                db,
                query,
                spec.prompt,
                {"kind": "clarification", "query_id": query.id, "clarification_id": clarification.id},
            )
            db.commit()
            return

        if outcome.decision == "DENIED":
            _finish(db, query, "DENIED", outcome.message, "DENIED", timings)
            _assistant_message(db, query, outcome.message, {"kind": "denied", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.denied",
                "query",
                query.id,
                outcome="denied",
                detail={"reason": outcome.unsupported_parts},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

        if outcome.decision == "UNSUPPORTED" or outcome.intent is None:
            _finish(db, query, "UNSUPPORTED", outcome.message, "UNSUPPORTED", timings)
            _assistant_message(db, query, outcome.message, {"kind": "unsupported", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.unsupported",
                "query",
                query.id,
                detail={"reason": outcome.unsupported_parts},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

        intent = outcome.intent
        if inherited:
            if inherited.get("dimensions") and not intent.dimensions:
                intent.dimensions = inherited["dimensions"]
                intent.assumptions.append("Kept the grouping from the previous question in this conversation.")
            if inherited.get("filters") and not intent.filters:
                intent.filters = inherited["filters"]
        query.intent = intent.model_dump()
        query.state = "INTENT_READY"

        metric = catalog.metrics.get(intent.metric_key)
        if metric is None:
            message = "The selected metric is no longer approved for this source."
            _finish(db, query, "UNSUPPORTED", message, "UNSUPPORTED", timings)
            db.commit()
            return

        plan_started = time.perf_counter()
        try:
            plan = build_plan(intent, metric)
        except ValueError:
            message = "I could not build a safe query from that request. Try rephrasing the question."
            _finish(db, query, "REJECTED", message, "CLEAR", timings)
            query.error_code = "PLAN_INVALID"
            audit.record(
                db,
                auth,
                "query.rejected",
                "query",
                query.id,
                outcome="blocked",
                detail={"reason": "plan_invalid"},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return
        query.plan = {
            "dimensions": plan.dimensions,
            "labels": plan.labels,
            "filters_applied": plan.filters_applied,
            "time_start": plan.time_start.isoformat() if plan.time_start else None,
            "time_end": plan.time_end.isoformat() if plan.time_end else None,
        }
        query.sql = plan.sql
        query.sql_params = plan.params
        _touch(query, db, "PLAN_READY", timings, "plan_ms", plan_started)

        validation_started = time.perf_counter()
        validation = validate_sql(
            plan.sql, metric.dialect, catalog.objects, settings.max_rows, settings.max_sql_bytes
        )
        query.validation = validation.as_dict()
        timings["validation_ms"] = int((time.perf_counter() - validation_started) * 1000)
        if not validation.ok:
            query.state = "REJECTED"
            query.error_code = validation.code
            query.answer = (
                "I built a query for this question, but it was blocked by the safety policy. No data was read."
            )
            _finish(db, query, "REJECTED", query.answer, "CLEAR", timings)
            _assistant_message(db, query, query.answer, {"kind": "rejected", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.rejected",
                "query",
                query.id,
                outcome="blocked",
                detail={"code": validation.code},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

        query.sql = validation.sql
        query.state = "READY_TO_EXECUTE"
        db.commit()

        execute_started = time.perf_counter()
        connector = build_connector(source)
        query.state = "RUNNING"
        db.commit()
        try:
            result = await connector.execute_query(
                ConnectorQueryRequest(
                    sql=validation.sql,
                    params=plan.params,
                    max_rows=settings.max_rows,
                    timeout_ms=settings.statement_timeout_ms,
                )
            )
        except ConnectorError as exc:
            timings["execution_ms"] = int((time.perf_counter() - execute_started) * 1000)
            state = {
                ErrorCategory.QUERY_TIMEOUT: "TIMED_OUT",
                ErrorCategory.CANCELLED: "CANCELLED",
            }.get(exc.category, "FAILED")
            query.error_code = exc.category
            _finish(db, query, state, exc.safe_message, "CLEAR", timings)
            _assistant_message(
                db, query, exc.safe_message, {"kind": "error", "query_id": query.id, "code": exc.category}
            )
            audit.record(
                db,
                auth,
                "query.failed",
                "query",
                query.id,
                outcome="error",
                detail={"category": exc.category},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

        timings["execution_ms"] = int((time.perf_counter() - execute_started) * 1000)
        shape_ok, checks, result_limitations = validate_result(metric, result, intent)
        query.state = "RESULT_VALIDATED"

        answer = summarize(metric, intent, result, source, result_limitations)
        limitations = limitations_for(metric, source, result_limitations)
        if not shape_ok:
            limitations.append("Result shape did not match the expected metric output; treat this answer with caution.")

        execution = QueryExecution(
            tenant_id=query.tenant_id,
            query_id=query.id,
            status="PARTIAL" if result.truncated else "SUCCEEDED",
            columns=[
                {
                    "name": column["name"],
                    "label": plan.labels.get(column["name"], column["name"]),
                    "type": column.get("type", "text"),
                }
                for column in result.columns
            ],
            rows=result.rows,
            row_count=result.row_count,
            truncated=result.truncated,
            duration_ms=result.duration_ms,
            result_hash=hashlib.sha256(json.dumps(result.rows, sort_keys=True, default=str).encode()).hexdigest(),
            freshness={
                "mode": source.freshness_mode,
                "label": freshness_label(source),
                "watermark": source.freshness_watermark.isoformat() if source.freshness_watermark else None,
                "queried_at": _now().isoformat(),
            },
            executed_at=utcnow(),
        )
        db.add(execution)

        query.validation = {
            **validation.as_dict(),
            "checks": validation.as_dict()["checks"] + checks,
            "limitations": limitations,
        }
        query.state = "ANSWER_READY"
        _finish(db, query, "DELIVERED", answer, "CLEAR", timings)

        conversation = db.get(Conversation, query.conversation_id) if query.conversation_id else None
        if conversation:
            context = dict(conversation.context or {})
            context["last_intent"] = intent.model_dump()
            context.pop("resolved", None)
            conversation.context = context
        _assistant_message(db, query, answer, {"kind": "answer", "query_id": query.id, "execution_id": execution.id})
        audit.record(
            db,
            auth,
            "query.executed",
            "query",
            query.id,
            detail={
                "metric": metric.key,
                "source_id": source.id,
                "row_count": result.row_count,
                "truncated": result.truncated,
                "sql_sha256": hashlib.sha256(validation.sql.encode()).hexdigest(),
            },
            correlation_id=query.correlation_id,
        )
        db.commit()


async def submit_clarification(
    db: Session, auth: AuthContext, query_id: str, answer: ClarificationAnswer
) -> QueryRequest:
    query = db.get(QueryRequest, query_id)
    if query is None or query.tenant_id != auth.tenant_id:
        raise LookupError("query not found")
    clarification = (
        db.execute(
            select(Clarification).where(
                Clarification.tenant_id == auth.tenant_id,
                Clarification.query_id == query_id,
                Clarification.status == "pending",
            )
        )
        .scalars()
        .first()
    )
    if clarification is None:
        raise LookupError("no pending clarification")

    if answer.option_id:
        option = next((item for item in clarification.options if str(item.get("id")) == answer.option_id), None)
        if option is None:
            raise ValueError("unknown clarification option")
        value = dict(option.get("value") or {})
    elif answer.value:
        value = dict(answer.value)
    elif answer.free_text:
        clarification.status = "answered"
        clarification.answer = {"free_text": answer.free_text}
        clarification.answered_at = utcnow()
        conversation = db.get(Conversation, query.conversation_id) if query.conversation_id else None
        if conversation:
            context = dict(conversation.context or {})
            context.setdefault("resolved", {})
            conversation.context = context
        follow_up = start_query(db, auth, answer.free_text, query.conversation_id, query.source_id)
        db.commit()
        await run_pipeline(follow_up.id)
        return follow_up
    else:
        raise ValueError("clarification answer is empty")

    clarification.status = "answered"
    clarification.answer = value
    clarification.answered_at = utcnow()
    query.state = "CLARIFICATION_RECEIVED"
    conversation = db.get(Conversation, query.conversation_id) if query.conversation_id else None
    if conversation:
        context = dict(conversation.context or {})
        resolved = dict(context.get("resolved", {}))
        resolved.update(value)
        context["resolved"] = resolved
        conversation.context = context
    db.commit()
    audit.record(
        db,
        auth,
        "query.clarification_answered",
        "query",
        query.id,
        detail={"prompt": clarification.prompt[:120], "value": value},
        correlation_id=query.correlation_id,
    )
    db.commit()
    await run_pipeline(query.id)
    db.refresh(query)
    return query


def cancel_query(db: Session, auth: AuthContext, query_id: str) -> QueryRequest:
    query = db.get(QueryRequest, query_id)
    if query is None or query.tenant_id != auth.tenant_id:
        raise LookupError("query not found")
    if query.state in {"RUNNING", "READY_TO_EXECUTE"}:
        raise RuntimeError("query is already executing and cannot be cancelled at this stage")
    if query.state in {"DELIVERED", "FAILED", "TIMED_OUT", "CANCELLED", "REJECTED"}:
        return query
    query.state = "CANCELLED"
    query.answer = "The query was cancelled before execution."
    query.completed_at = utcnow()
    db.commit()
    audit.record(db, auth, "query.cancelled", "query", query.id, correlation_id=query.correlation_id)
    db.commit()
    return query
