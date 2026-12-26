from __future__ import annotations

import hashlib
import json
import logging
import re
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
from ..llm import LLMError, LLMUnavailable, build_provider
from ..llm.registry import describe_configuration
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
from . import actions, nlu
from .guard import validate_sql
from .help import HELP_TOPICS, help_answer
from .intent import detect_intent, detect_without_catalog
from .planner import build_plan
from .records import RecordPlan, RecordsError, build_record_plan
from .semantic import load_catalog, semantic_version
from .summarize import (
    freshness_label,
    limitations_for,
    summarize,
    validate_result,
)
from .system_info import build_answer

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


def _system_answer_text(payload) -> str:
    def sentence(text: str) -> str:
        text = text.strip()
        return text if text.endswith((".", "!", "?")) else f"{text}."

    parts = [sentence(payload.title)]
    for fact in payload.facts:
        parts.append(sentence(f"{fact.label}: {fact.value}"))
    if payload.items:
        shown = payload.items[:8]
        more = len(payload.items) - len(shown)
        listed = ", ".join(shown) + (f", and {more} more" if more > 0 else "")
        parts.append(sentence(f"{payload.items_label or 'Details'}: {listed}"))
    return " ".join(parts)


def _answer_system_question(
    db: Session,
    auth: AuthContext,
    query: QueryRequest,
    timings: dict[str, int],
    kind: str,
    object_name: str | None = None,
) -> None:
    """Answer an application question from workspace state. No SQL, no source read."""
    started = time.perf_counter()
    payload = build_answer(db, query.tenant_id, kind, object_name=object_name)
    timings["answer_ms"] = int((time.perf_counter() - started) * 1000)
    query.intent = {"intent_type": "system_information", "question_type": kind, "system": payload.model_dump()}
    query.model_provider = "deterministic"
    query.model_name = "workspace-state-v1"
    query.validation = {
        "status": "passed",
        "checks": [
            {
                "name": "no_sql_executed",
                "passed": True,
                "detail": "Answered from workspace configuration; the source database was not queried.",
            }
        ],
        "limitations": [],
    }
    answer = _system_answer_text(payload)
    _finish(db, query, "DELIVERED", answer, "CLEAR", timings)
    _assistant_message(
        db,
        query,
        answer,
        {"kind": "system_information", "query_id": query.id, "question_type": kind},
    )
    audit.record(
        db,
        auth,
        "query.system_information",
        "query",
        query.id,
        detail={"question_type": kind},
        correlation_id=query.correlation_id,
    )
    db.commit()


def _answer_help(
    db: Session, auth: AuthContext, query: QueryRequest, timings: dict[str, int], help_key: str
) -> None:
    """Explain a feature from the curated help catalogue. No model call, no SQL."""
    topic = next((item for item in HELP_TOPICS if item.key == help_key), None)
    if topic is None:
        _finish(db, query, "UNSUPPORTED", "I do not have help for that yet.", "UNSUPPORTED", timings)
        return
    payload = help_answer(topic)
    query.intent = {
        "intent_type": "system_information",
        "question_type": f"help:{help_key}",
        "system": payload.model_dump(),
    }
    query.model_provider = "deterministic"
    query.model_name = "help-catalogue-v1"
    query.validation = {
        "status": "passed",
        "checks": [
            {
                "name": "no_sql_executed",
                "passed": True,
                "detail": "Answered from the built-in help catalogue; no source database was queried.",
            }
        ],
        "limitations": [],
    }
    answer = _system_answer_text(payload)
    _finish(db, query, "DELIVERED", answer, "CLEAR", timings)
    _assistant_message(db, query, answer, {"kind": "help", "query_id": query.id, "topic": help_key})
    audit.record(
        db,
        auth,
        "query.help",
        "query",
        query.id,
        detail={"topic": help_key},
        correlation_id=query.correlation_id,
    )
    db.commit()


def _records_answer_text(plan: RecordPlan, result, source: DataSource, kind: str) -> str:
    rows = result.row_count
    if kind == "aggregate":
        if rows == 0:
            return f"No rows in {plan.object_label} matched, so there is no value to report."
        row = result.rows[0]
        alias = next(iter(plan.labels))
        value = row.get(alias)
        label = plan.labels.get(alias, alias)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            formatted = f"{value:,.2f}".rstrip("0").rstrip(".")
        else:
            formatted = str(value)
        scope = f" grouped by {', '.join(plan.group_by)}" if plan.group_by else ""
        return f"{label} for {plan.object_label}{scope} is {formatted}. Read from {source.name}."
    if rows == 0:
        return (
            f"No {plan.object_label} records matched those filters in {source.name}. "
            "Adjust the filters and try again."
        )
    joined = f" joined with {plan.join_label}" if plan.join_label else ""
    return (
        f"Here are {rows} {plan.object_label} record{'' if rows == 1 else 's'}{joined} "
        f"from {source.name}."
    )


async def _answer_records(
    db: Session,
    auth: AuthContext,
    query: QueryRequest,
    catalog,
    spec,
    timings: dict[str, int],
    kind: str,
) -> None:
    """Run one bounded, guard-validated SELECT over approved objects."""
    settings = get_settings()
    source = catalog.source
    plan_started = time.perf_counter()
    try:
        plan = build_record_plan(spec, catalog, settings.max_rows)
    except RecordsError as exc:
        _finish(db, query, "UNSUPPORTED", exc.message, "UNSUPPORTED", timings)
        _assistant_message(db, query, exc.message, {"kind": "unsupported", "query_id": query.id})
        audit.record(
            db,
            auth,
            "query.records_rejected",
            "query",
            query.id,
            detail={"code": exc.code},
            correlation_id=query.correlation_id,
        )
        db.commit()
        return

    validation = validate_sql(plan.sql, source.dialect, catalog.objects, settings.max_rows, settings.max_sql_bytes)
    timings["plan_ms"] = int((time.perf_counter() - plan_started) * 1000)
    if not validation.ok:
        message = (
            "I built a query for that request, but the safety policy blocked it. No data was read."
        )
        query.validation = validation.as_dict()
        query.state = "REJECTED"
        query.error_code = validation.code
        _finish(db, query, "REJECTED", message, "CLEAR", timings)
        _assistant_message(db, query, message, {"kind": "rejected", "query_id": query.id})
        audit.record(
            db,
            auth,
            "query.rejected",
            "query",
            query.id,
            outcome="blocked",
            detail={"code": validation.code, "object": plan.object_name},
            correlation_id=query.correlation_id,
        )
        db.commit()
        return

    query.sql = validation.sql
    query.sql_params = plan.params
    query.state = "READY_TO_EXECUTE"
    db.commit()

    execute_started = time.perf_counter()
    try:
        result = await build_connector(source).execute_query(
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
        _assistant_message(db, query, exc.safe_message, {"kind": "error", "query_id": query.id, "code": exc.category})
        audit.record(
            db,
            auth,
            "query.failed",
            "query",
            query.id,
            outcome="error",
            detail={"category": exc.category, "object": plan.object_name},
            correlation_id=query.correlation_id,
        )
        db.commit()
        return
    timings["execution_ms"] = int((time.perf_counter() - execute_started) * 1000)

    execution = QueryExecution(
        tenant_id=query.tenant_id,
        query_id=query.id,
        status="PARTIAL" if result.truncated else "SUCCEEDED",
        columns=[
            {
                "name": column["name"],
                "label": plan.labels.get(column["name"], column["label"]),
                "type": column.get("type", "text"),
            }
            for column in plan.columns
        ],
        rows=result.rows,
        row_count=result.row_count,
        truncated=result.truncated,
        duration_ms=result.duration_ms,
        result_hash=hashlib.sha256(
            json.dumps(result.rows, sort_keys=True, default=str).encode()
        ).hexdigest(),
        freshness={
            "mode": source.freshness_mode,
            "label": freshness_label(source),
            "watermark": source.freshness_watermark.isoformat() if source.freshness_watermark else None,
            "queried_at": _now().isoformat(),
        },
        executed_at=utcnow(),
    )
    db.add(execution)

    answer = _records_answer_text(plan, result, source, kind)
    limitations = [
        f"Results are capped at {plan.limit} rows per request; page through with offset for more."
        if not plan.is_aggregate
        else "Aggregates are computed by the database over the approved scope only."
    ]
    if plan.filters_applied:
        limitations.append("Only the filters shown were applied; no implicit date filter was added.")
    if result.truncated:
        limitations.append("The result was truncated by the row cap.")

    query.intent = {
        "intent_type": "records",
        "answer_kind": kind,
        "object": plan.object_name,
        "records": {
            "object_name": plan.object_name,
            "object_label": plan.object_label,
            "is_aggregate": plan.is_aggregate,
            "limit": plan.limit,
            "offset": plan.offset,
            "filters": plan.filters_applied,
            "group_by": plan.group_by,
            "join_object": plan.join_object,
            "join_label": plan.join_label,
        },
    }
    query.validation = {
        **validation.as_dict(),
        "checks": validation.as_dict()["checks"]
        + [{"name": "row_count", "passed": True, "detail": f"{result.row_count} rows returned."}],
        "limitations": limitations,
    }
    query.model_provider = "deterministic"
    query.model_name = "record-planner-v1"
    query.state = "ANSWER_READY"
    _finish(db, query, "DELIVERED", answer, "CLEAR", timings)

    conversation = db.get(Conversation, query.conversation_id) if query.conversation_id else None
    if conversation:
        context = dict(conversation.context or {})
        context["last_records"] = {
            "object": plan.object_name,
            "filters": plan.filters_applied,
            "limit": plan.limit,
            "offset": plan.offset,
            "answer_kind": kind,
        }
        conversation.context = context
    _assistant_message(
        db, query, answer, {"kind": "records", "query_id": query.id, "execution_id": execution.id}
    )
    audit.record(
        db,
        auth,
        "query.records",
        "query",
        query.id,
        detail={
            "object": plan.object_name,
            "kind": kind,
            "row_count": result.row_count,
            "limit": plan.limit,
            "sql_sha256": hashlib.sha256(validation.sql.encode()).hexdigest(),
        },
        correlation_id=query.correlation_id,
    )
    db.commit()


async def _interpret_with_model(
    question: str, catalog, timings: dict[str, int]
) -> tuple[nlu.Proposal | None, dict[str, Any]]:
    """Ask the configured provider for a catalog-validated proposal. Never raises."""
    settings = get_settings()
    record: dict[str, Any] = {
        "status": "not_configured",
        "provider": "deterministic",
        "model": "rules-v1",
        "config": describe_configuration(settings),
    }
    try:
        provider = build_provider(settings)
    except LLMUnavailable as exc:
        logger.warning("interpretation provider misconfigured: %s", exc.detail or exc.message)
        record.update(status="unavailable", error_code=exc.code)
        return None, record
    if provider is None:
        return None, record

    started = time.perf_counter()
    try:
        proposal, completion = await nlu.propose(
            provider, question, catalog, max_tokens=settings.llm_max_tokens
        )
    except LLMError as exc:
        logger.warning("interpretation failed code=%s detail=%s", exc.code, exc.detail)
        record.update(status="failed", error_code=exc.code, error_message=exc.message)
        timings["interpretation_ms"] = int((time.perf_counter() - started) * 1000)
        return None, record

    timings["interpretation_ms"] = int((time.perf_counter() - started) * 1000)
    record.update(status="ok", provider=provider.name, model=completion.model)
    return proposal, record


def _answer_conversation(
    db: Session, auth: AuthContext, query: QueryRequest, timings: dict[str, int], message: str
) -> None:
    query.intent = {"intent_type": "conversation", "answer_kind": "conversation"}
    query.model_provider = "deterministic"
    query.model_name = "conversation-v1"
    query.validation = {
        "status": "passed",
        "checks": [
            {
                "name": "no_sql_executed",
                "passed": True,
                "detail": "Conversational message; no query was planned.",
            }
        ],
        "limitations": [],
    }
    _finish(db, query, "DELIVERED", message, "CLEAR", timings)
    _assistant_message(db, query, message, {"kind": "conversation", "query_id": query.id})
    db.commit()


ACTION_DENIED_CODES = {"FORBIDDEN", "SOURCE_READ_ONLY"}
ACTION_UNSUPPORTED_CODES = {"OBJECT_NOT_IN_SCOPE", "OBJECT_READ_ONLY", "NO_PRIMARY_KEY", "OPERATION_UNSUPPORTED"}
ACTION_CLARIFY_CODES = {"KEY_REQUIRED", "REQUIRED_FIELDS_MISSING", "NOTHING_TO_UPDATE"}


def _missing_prompt(draft, catalog) -> tuple[str, str]:
    table = draft.object_name or "table"
    if "table" in draft.missing:
        return (
            "Which table should I change?",
            "A data change needs an approved table before I can build a preview.",
        )
    if "record identifier" in draft.missing:
        return (
            f"Which {table} record should I change?",
            "Data changes are scoped to one record, identified by its primary key.",
        )
    if "new values" in draft.missing:
        return (
            f"What should change on that {table} record?",
            "Tell me the field and the new value, for example: status to completed.",
        )
    return (
        f"Which fields should the new {table} record have?",
        "Give the field values, for example: name=Ada, email=ada@example.com.",
    )


def _preview_action(
    db: Session, auth: AuthContext, query: QueryRequest, draft, timings: dict[str, int], catalog
) -> None:
    """Turn a recognised change request into a stored preview. Nothing is written here."""
    if draft.missing:
        prompt, reason = _missing_prompt(draft, catalog)
        from .intent import ClarificationSpec

        _clarification_for(
            db,
            query,
            ClarificationSpec(prompt=prompt, reason=reason, field=draft.missing[0], options=[]),
            timings,
        )
        return

    key = {draft.key_field: draft.key_value} if draft.key_field and draft.key_value else None
    try:
        if key is None and getattr(draft, "lookup", None):
            key = actions.resolve_key(
                db, auth, catalog.source.id, draft.object_name or "", draft.lookup
            )
        action, _token = actions.preview(
            db,
            auth,
            source_id=catalog.source.id,
            object_name=draft.object_name or "",
            operation=draft.operation,
            key=key,
            values=draft.values,
        )
    except actions.ActionError as exc:
        query.decision = "DENIED" if exc.code in ACTION_DENIED_CODES else "CLEAR"
        if exc.code in ACTION_DENIED_CODES:
            _finish(db, query, "DENIED", exc.message, "DENIED", timings)
            _assistant_message(db, query, exc.message, {"kind": "denied", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.denied",
                "query",
                query.id,
                outcome="denied",
                detail={"code": exc.code, "operation": draft.operation},
                correlation_id=query.correlation_id,
            )
        elif exc.code in ACTION_UNSUPPORTED_CODES:
            _finish(db, query, "UNSUPPORTED", exc.message, "UNSUPPORTED", timings)
            _assistant_message(db, query, exc.message, {"kind": "unsupported", "query_id": query.id})
        elif exc.code in ACTION_CLARIFY_CODES:
            from .intent import ClarificationSpec

            _clarification_for(
                db,
                query,
                ClarificationSpec(
                    prompt=exc.message,
                    reason="A data change needs complete, valid values before a preview can be built.",
                    field="action",
                    options=[],
                ),
                timings,
            )
            return
        else:
            _finish(db, query, "DELIVERED", exc.message, "CLEAR", timings)
            _assistant_message(db, query, exc.message, {"kind": "action_error", "query_id": query.id})
        db.commit()
        return

    verb = {"create": "Create", "update": "Update", "delete": "Delete"}[action.operation]
    answer = (
        f"{verb} preview for {action.object_name.replace('_', ' ')}: "
        f"{len((action.preview or {}).get('changes', []))} field(s) affected. "
        "Review the change and confirm it to apply. Nothing has been written yet."
    )
    query.intent = {
        "intent_type": "action",
        "answer_kind": "action_preview",
        "action_id": action.id,
        "operation": action.operation,
        "object": action.object_name,
    }
    query.validation = {
        "status": "passed",
        "checks": [
            {
                "name": "preview_only",
                "passed": True,
                "detail": "No statement was executed; the change waits for explicit confirmation.",
            }
        ],
        "limitations": [
            "The preview expires after 10 minutes.",
            "If the record changes before you confirm, the action is rejected and must be previewed again.",
        ],
    }
    query.model_provider = "deterministic"
    query.model_name = "action-engine-v1"
    _finish(db, query, "ACTION_REQUIRED", answer, "CLEAR", timings)
    _assistant_message(
        db, query, answer, {"kind": "action_preview", "query_id": query.id, "action_id": action.id}
    )
    audit.record(
        db,
        auth,
        "action.previewed",
        "query",
        query.id,
        detail={"action_id": action.id, "operation": action.operation, "object": action.object_name},
        correlation_id=query.correlation_id,
    )
    db.commit()


def _clarification_for(
    db: Session, query: QueryRequest, spec, timings: dict[str, int]
) -> None:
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
            preflight = detect_without_catalog(query.question)
            if preflight is not None and preflight.system_kind:
                _answer_system_question(db, auth, query, timings, preflight.system_kind)
                return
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

        # Policy and workspace questions are decided before any catalog or SQL work so a
        # denial never depends on catalog state, and a workspace answer never runs a query.
        preflight = detect_without_catalog(query.question)
        if preflight is not None and preflight.system_kind:
            _answer_system_question(db, auth, query, timings, preflight.system_kind)
            return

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

        if outcome.system_kind:
            _answer_system_question(
                db, auth, query, timings, outcome.system_kind, outcome.object_name
            )
            return

        if outcome.answer_kind == "conversation":
            _answer_conversation(db, auth, query, timings, outcome.message)
            return

        if outcome.help_key:
            _answer_help(db, auth, query, timings, outcome.help_key)
            return

        if outcome.records is not None:
            await _answer_records(
                db, auth, query, catalog, outcome.records, timings, outcome.answer_kind or "records"
            )
            return

        if outcome.action is not None:
            _preview_action(db, auth, query, outcome.action, timings, catalog)
            return

        if outcome.decision == "AMBIGUOUS" and outcome.clarification:
            _clarification_for(db, query, outcome.clarification, timings)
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

        if outcome.decision == "NOT_SUPPORTED":
            _finish(db, query, "NOT_SUPPORTED", outcome.message, "NOT_SUPPORTED", timings)
            _assistant_message(
                db, query, outcome.message, {"kind": "not_supported", "query_id": query.id}
            )
            audit.record(
                db,
                auth,
                "query.not_supported",
                "query",
                query.id,
                detail={"feature": outcome.unsupported_parts},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

        intent = outcome.intent
        interpretation: dict[str, Any] | None = None

        # The rules engine could not map the wording. Ask the configured model for a
        # catalog-validated proposal; it may only select approved metrics and dimensions.
        if outcome.decision == "UNSUPPORTED" and "unmapped_question" in outcome.unsupported_parts:
            proposal, interpretation = await _interpret_with_model(query.question, catalog, timings)
            query.validation = {"interpretation": interpretation}
            if proposal is not None:
                query.model_provider = interpretation.get("provider")
                query.model_name = interpretation.get("model")
                if proposal.intent_type == "system_information" and proposal.question_type:
                    _answer_system_question(db, auth, query, timings, proposal.question_type)
                    return
                if proposal.intent_type == "business_query":
                    intent = nlu.proposal_to_intent(proposal, catalog)
                    query.decision = "CLEAR"
                elif proposal.intent_type == "ambiguous":
                    _clarification_for(
                        db, query, nlu.proposal_to_clarification(proposal, catalog), timings
                    )
                    return
                elif proposal.intent_type == "not_supported":
                    message = (
                        "That capability is not available in this workspace yet. "
                        "I can answer questions about approved metrics and explain how your data is connected."
                    )
                    _finish(db, query, "NOT_SUPPORTED", message, "NOT_SUPPORTED", timings)
                    _assistant_message(
                        db, query, message, {"kind": "not_supported", "query_id": query.id}
                    )
                    audit.record(
                        db,
                        auth,
                        "query.not_supported",
                        "query",
                        query.id,
                        detail={"source": "model", "reason": proposal.reason},
                        correlation_id=query.correlation_id,
                    )
                    db.commit()
                    return

        if intent is None:
            _finish(db, query, "UNSUPPORTED", outcome.message, "UNSUPPORTED", timings)
            _assistant_message(db, query, outcome.message, {"kind": "unsupported", "query_id": query.id})
            audit.record(
                db,
                auth,
                "query.unsupported",
                "query",
                query.id,
                detail={"reason": outcome.unsupported_parts, "interpretation": (interpretation or {}).get("status")},
                correlation_id=query.correlation_id,
            )
            db.commit()
            return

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
        query.validation = {
            **validation.as_dict(),
            **({"interpretation": interpretation} if interpretation else {}),
        }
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
            **({"interpretation": interpretation} if interpretation else {}),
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


FIELD_ANSWER = re.compile(r"^([A-Za-z_]{2,30})\s*(?:is|=|:)\s*(\S.*)$")


def _clarified_question(question: str, free_text: str) -> str:
    """Keep the original request and add the detail the user just gave.

    "Add a product named Widget priced at 9.99" plus "category is hardware" becomes one
    sentence again, so the change is still recognised instead of being read as a new question.
    """
    detail = free_text.strip().rstrip(".")
    match = FIELD_ANSWER.match(detail)
    if match:
        detail = f"{match.group(1).lower()}={match.group(2).strip()}"
    return f"{question.rstrip().rstrip(',')}, {detail}"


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
        follow_up = start_query(
            db,
            auth,
            _clarified_question(query.question, answer.free_text),
            query.conversation_id,
            query.source_id,
        )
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
