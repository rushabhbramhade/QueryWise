from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .engine.actions import action_out
from .models import (
    ActionRequest,
    Clarification,
    Conversation,
    DataObject,
    DataSource,
    GlossaryTerm,
    MetricDefinition,
    QueryExecution,
    QueryRequest,
    Relationship,
    User,
)
from .schemas import (
    ClarificationOut,
    ColumnResult,
    ConversationOut,
    ConversationSummary,
    GlossaryOut,
    Intent,
    MessageOut,
    MetricOut,
    ObjectOut,
    OverviewOut,
    ProvenanceOut,
    QueryOut,
    QuerySummary,
    RecordsOut,
    RelationshipOut,
    ResultOut,
    SourceOut,
    SystemInfoOut,
    TimeRange,
    UserOut,
)
from .security import AuthContext
from .seed import starter_questions


def source_out(db: Session, source: DataSource) -> SourceOut:
    objects = db.execute(select(DataObject).where(DataObject.source_id == source.id)).scalars().all()
    return SourceOut(
        **{
            "id": source.id,
            "name": source.name,
            "connector_type": source.connector_type,
            "connection_mode": source.connection_mode,
            "status": source.status,
            "dialect": source.dialect,
            "freshness_mode": source.freshness_mode,
            "freshness_watermark": source.freshness_watermark,
            "last_tested_at": source.last_tested_at,
            "last_schema_refresh_at": source.last_schema_refresh_at,
            "schema_version": source.schema_version,
            "capabilities": source.capabilities or {},
            "object_count": len(objects),
            "allowed_object_count": sum(1 for obj in objects if obj.is_allowed),
        }
    )


def object_out(db: Session, obj: DataObject) -> ObjectOut:
    columns = sorted(obj.columns, key=lambda column: column.name)
    return ObjectOut(
        id=obj.id,
        name=obj.name,
        schema_name=obj.schema_name,
        kind=obj.kind,
        row_estimate=obj.row_estimate,
        is_allowed=obj.is_allowed,
        columns=[
            {
                "id": column.id,
                "name": column.name,
                "data_type": column.data_type,
                "nullable": column.nullable,
                "is_primary_key": column.is_primary_key,
                "sensitivity": column.sensitivity,
                "is_excluded": column.is_excluded,
            }
            for column in columns
        ],
    )


def metric_out(metric: MetricDefinition) -> MetricOut:
    return MetricOut.model_validate(metric)


def glossary_out(term: GlossaryTerm) -> GlossaryOut:
    return GlossaryOut.model_validate(term)


def relationship_out(relationship: Relationship) -> RelationshipOut:
    return RelationshipOut.model_validate(relationship)


def clarification_out(clarification: Clarification | None) -> ClarificationOut | None:
    if clarification is None:
        return None
    return ClarificationOut.model_validate(clarification)


def query_summary(
    db: Session, query: QueryRequest, source_name: str | None = None, user_name: str | None = None
) -> QuerySummary:
    execution = db.execute(select(QueryExecution).where(QueryExecution.query_id == query.id)).scalars().first()
    metric_name = None
    intent_payload = dict(query.intent or {})
    records_payload = intent_payload.get("records") or {}
    if records_payload:
        metric_name = records_payload.get("object_label")
    elif query.intent:
        metric = (
            db.execute(
                select(MetricDefinition).where(
                    MetricDefinition.tenant_id == query.tenant_id,
                    MetricDefinition.source_id == query.source_id,
                    MetricDefinition.key == query.intent.get("metric_key"),
                )
            )
            .scalars()
            .first()
        )
        metric_name = metric.business_name if metric else None
    action_status = None
    action_undone = False
    if intent_payload.get("action_id"):
        action_row = db.get(ActionRequest, intent_payload["action_id"])
        if action_row is not None and action_row.tenant_id == query.tenant_id:
            action_status = action_row.status
            action_undone = action_row.undone_at is not None
    return QuerySummary(
        id=query.id,
        question=query.question,
        state=query.state,
        decision=query.decision,
        source_name=source_name,
        metric_name=metric_name,
        row_count=execution.row_count if execution else None,
        freshness_label=(execution.freshness or {}).get("label") if execution else None,
        created_at=query.created_at,
        user_name=user_name,
        answer_kind=answer_kind_for(query),
        action_status=action_status,
        action_undone=action_undone,
    )


def answer_kind_for(query: QueryRequest) -> str | None:
    """The answer category shown in history: metric, records, system, help or conversation."""
    payload = dict(query.intent or {})
    if payload.get("answer_kind"):
        return str(payload["answer_kind"])
    if payload.get("intent_type") == "system_information":
        return "system_information"
    if payload.get("metric_key"):
        return "metric_answer"
    if payload.get("intent_type") == "conversation":
        return "conversation"
    return None


def query_out(db: Session, auth: AuthContext, query: QueryRequest) -> QueryOut:
    execution = db.execute(select(QueryExecution).where(QueryExecution.query_id == query.id)).scalars().first()
    clarification = (
        db.execute(
            select(Clarification).where(Clarification.query_id == query.id).order_by(Clarification.created_at.desc())
        )
        .scalars()
        .first()
    )
    intent_payload = dict(query.intent or {})
    is_system_answer = intent_payload.get("intent_type") == "system_information"
    is_metric_answer = bool(intent_payload.get("metric_key"))
    intent = Intent(**intent_payload) if is_metric_answer else None
    system = SystemInfoOut(**intent_payload["system"]) if is_system_answer else None
    records = RecordsOut(**intent_payload["records"]) if intent_payload.get("records") else None
    action = None
    if intent_payload.get("action_id"):
        action_row = db.get(ActionRequest, intent_payload["action_id"])
        if action_row is not None and action_row.tenant_id == query.tenant_id:
            action = action_out(action_row)
    source = db.get(DataSource, query.source_id) if query.source_id else None

    result = None
    if execution:
        result = ResultOut(
            status=execution.status,
            columns=[ColumnResult(**column) for column in execution.columns],
            rows=execution.rows,
            row_count=execution.row_count,
            truncated=execution.truncated,
            duration_ms=execution.duration_ms,
        )

    provenance = None
    if source and (intent is not None or records is not None):
        metric = (
            db.execute(
                select(MetricDefinition).where(
                    MetricDefinition.tenant_id == query.tenant_id,
                    MetricDefinition.source_id == source.id,
                    MetricDefinition.key == intent.metric_key,
                )
            )
            .scalars()
            .first()
        ) if intent else None
        validation = query.validation or {}
        can_inspect = auth.can("inspect_sql")
        provenance = ProvenanceOut(
            source_id=source.id,
            source_name=source.name,
            connection_mode=source.connection_mode,
            freshness_label=(execution.freshness or {}).get("label") if execution else _freshness(source),
            freshness_watermark=source.freshness_watermark,
            schema_version=source.schema_version,
            metric_key=intent.metric_key if intent else "",
            metric_name=(metric.business_name if metric else intent.metric_key) if intent else "",
            metric_unit=(metric.unit if metric else "number") if intent else "number",
            metric_version=(metric.version if metric else intent.metric_version) if intent else 1,
            metric_owner=(metric.owner if metric else "unknown") if intent else "",
            metric_definition=(metric.description if metric else "") if intent else "",
            object_name=records.object_name if records else None,
            object_label=records.object_label if records else None,
            filters=intent.filters if intent else {
                item.get("column"): item.get("value") for item in (records.filters if records else [])
            },
            time_range=intent.time_range if intent and isinstance(intent.time_range, TimeRange) else None,
            dimensions=intent.dimensions if intent else list(records.group_by if records else []),
            assumptions=intent.assumptions if intent else [],
            validation_status=validation.get("status", ""),
            validation_checks=validation.get("checks", []),
            executed_at=execution.executed_at if execution else None,
            correlation_id=query.correlation_id,
            sql=query.sql if can_inspect else None,
            sql_redacted=not can_inspect,
            limitations=validation.get("limitations", []),
            model_provider=query.model_provider,
            model_name=query.model_name,
            model_status=(query.validation or {}).get("interpretation", {}).get("status"),
            prompt_version=query.prompt_version,
        )

    return QueryOut(
        id=query.id,
        conversation_id=query.conversation_id,
        question=query.question,
        state=query.state,
        decision=query.decision,
        answer=query.answer,
        intent=intent,
        result=result,
        provenance=provenance,
        clarification=clarification_out(clarification),
        system=system,
        records=records,
        action=action,
        answer_kind=answer_kind_for(query),
        error_code=query.error_code,
        error_message=query.error_message,
        correlation_id=query.correlation_id,
        latency_ms=query.latency_ms or {},
        created_at=query.created_at,
        completed_at=query.completed_at,
    )


def _freshness(source: DataSource) -> str:
    if source.freshness_mode == "live":
        return "Live — queried at request time"
    if source.freshness_mode == "uploaded_snapshot":
        return "Uploaded snapshot"
    return "Freshness unknown"


def conversation_out(db: Session, conversation: Conversation) -> ConversationOut:
    from .models import Message

    messages = (
        db.execute(select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at))
        .scalars()
        .all()
    )
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        context=conversation.context or {},
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[MessageOut.model_validate(message) for message in messages],
    )


def overview(db: Session, auth: AuthContext) -> OverviewOut:
    sources = db.execute(select(DataSource).where(DataSource.tenant_id == auth.tenant_id)).scalars().all()
    since = datetime.now(UTC) - timedelta(days=7)
    queries = (
        db.execute(
            select(QueryRequest).where(QueryRequest.tenant_id == auth.tenant_id, QueryRequest.created_at >= since)
        )
        .scalars()
        .all()
    )
    delivered = [query for query in queries if query.state == "DELIVERED"]
    clarified = [query for query in queries if query.decision == "AMBIGUOUS"]
    recent = (
        db.execute(
            select(QueryRequest)
            .where(QueryRequest.tenant_id == auth.tenant_id)
            .order_by(QueryRequest.created_at.desc())
            .limit(6)
        )
        .scalars()
        .all()
    )
    users = {
        user.id: user.name for user in db.execute(select(User).where(User.tenant_id == auth.tenant_id)).scalars().all()
    }
    source_names = {source.id: source.name for source in sources}

    return OverviewOut(
        greeting_name=auth.user.name.split()[0],
        source_count=len(sources),
        connected_source_count=sum(1 for source in sources if source.status == "connected"),
        query_count_7d=len(queries),
        clarification_rate=round(len(clarified) / len(queries), 3) if queries else 0.0,
        success_rate=round(len(delivered) / len(queries), 3) if queries else 0.0,
        starter_questions=starter_questions(db, auth.tenant_id),
        recent_queries=[
            query_summary(
                db,
                query,
                source_names.get(query.source_id),
                users.get(query.user_id),
            )
            for query in recent
        ],
        sources=[source_out(db, source) for source in sources],
    )


def count_objects(db: Session, source_id: str) -> int:
    return db.execute(
        select(func.count()).select_from(DataObject).where(DataObject.source_id == source_id)
    ).scalar_one()


def user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


def conversation_summary(conversation: Conversation) -> ConversationSummary:
    return ConversationSummary.model_validate(conversation)
