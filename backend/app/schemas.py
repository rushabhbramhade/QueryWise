from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Decision = Literal["CLEAR", "AMBIGUOUS", "UNSUPPORTED", "NOT_SUPPORTED", "DENIED"]
Role = Literal["owner", "admin", "analyst", "business_user"]
QueryState = Literal[
    "RECEIVED",
    "AUTHORIZED",
    "CONTEXT_RETRIEVED",
    "INTENT_READY",
    "CLARIFICATION_REQUIRED",
    "CLARIFICATION_RECEIVED",
    "UNSUPPORTED",
    "NOT_SUPPORTED",
    "DENIED",
    "PLAN_READY",
    "SQL_CANDIDATE",
    "VALIDATING",
    "REJECTED",
    "READY_TO_EXECUTE",
    "RUNNING",
    "SUCCEEDED",
    "PARTIAL",
    "FAILED",
    "TIMED_OUT",
    "CANCELLED",
    "RESULT_VALIDATED",
    "ANSWER_READY",
    "ACTION_REQUIRED",
    "DELIVERED",
]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth -------------------------------------------------------------------


class LoginRequest(BaseModel):
    email: str
    password: str


class UserOut(ORMModel):
    id: str
    name: str
    email: str
    role: Role
    tenant_id: str


class TenantOut(ORMModel):
    id: str
    name: str
    slug: str


class SessionOut(BaseModel):
    token: str
    user: UserOut
    tenant: TenantOut
    permissions: list[str]


# --- sources ----------------------------------------------------------------


class SourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    connector_type: Literal["postgres", "demo_commerce"]
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str | None = None
    username: str | None = None
    password: str | None = None
    ssl_mode: Literal["require", "verify-full", "prefer"] = "require"
    sample: bool = False


class ColumnOut(ORMModel):
    id: str
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool
    sensitivity: str
    is_excluded: bool


class ObjectOut(ORMModel):
    id: str
    name: str
    schema_name: str
    kind: str
    row_estimate: int | None
    is_allowed: bool
    columns: list[ColumnOut] = []


class SourceOut(ORMModel):
    id: str
    name: str
    connector_type: str
    connection_mode: str
    status: str
    dialect: str
    freshness_mode: str
    freshness_watermark: datetime | None
    last_tested_at: datetime | None
    last_schema_refresh_at: datetime | None
    schema_version: int
    capabilities: dict[str, Any]
    object_count: int = 0
    allowed_object_count: int = 0


class ConnectionTestOut(BaseModel):
    ok: bool
    message: str
    detail: dict[str, Any] = {}
    tested_at: datetime


class ScopeUpdate(BaseModel):
    allowed_objects: list[str]
    excluded_columns: list[str] = []


# --- semantic catalog -------------------------------------------------------


class MetricOut(ORMModel):
    id: str
    key: str
    business_name: str
    description: str
    synonyms: list[str]
    unit: str
    grain: str
    owner: str
    status: str
    version: int
    dialect: str
    dimensions: dict[str, Any]
    parameters: dict[str, Any]
    notes: str | None


class GlossaryOut(ORMModel):
    id: str
    term: str
    synonyms: list[str]
    description: str
    metric_key: str | None
    owner: str
    status: str
    version: int


class RelationshipOut(ORMModel):
    id: str
    left_object: str
    left_column: str
    right_object: str
    right_column: str
    cardinality: str
    origin: str
    confidence: float | None
    approval_status: str


class MetricCreate(BaseModel):
    source_id: str
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,60}$")
    business_name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=1000)
    synonyms: list[str] = []
    from_sql: str = Field(min_length=3, max_length=500)
    expression: str = Field(min_length=3, max_length=500)
    time_column: str | None = Field(default=None, max_length=120)
    status_column: str | None = Field(default=None, max_length=120)
    unit: Literal["currency", "number", "text"] = "number"
    dimensions: dict[str, Any] = {}
    default_filters: list[str] = []
    owner: str = Field(min_length=2, max_length=120)


class MetricUpdate(BaseModel):
    business_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, min_length=5, max_length=1000)
    owner: str | None = Field(default=None, min_length=2, max_length=120)
    unit: Literal["currency", "number", "text"] | None = None
    synonyms: list[str] | None = None


class GlossaryCreate(BaseModel):
    term: str = Field(min_length=2, max_length=120)
    synonyms: list[str] = []
    description: str = Field(min_length=5, max_length=1000)
    metric_key: str | None = Field(default=None, max_length=80)
    owner: str = Field(default="Data team", min_length=2, max_length=120)


class GlossaryUpdate(BaseModel):
    term: str | None = Field(default=None, min_length=2, max_length=120)
    synonyms: list[str] | None = None
    description: str | None = Field(default=None, min_length=5, max_length=1000)
    metric_key: str | None = Field(default=None, max_length=80)
    owner: str | None = Field(default=None, min_length=2, max_length=120)


class RelationshipCreate(BaseModel):
    source_id: str
    left_object: str = Field(min_length=1, max_length=120)
    left_column: str = Field(min_length=1, max_length=120)
    right_object: str = Field(min_length=1, max_length=120)
    right_column: str = Field(min_length=1, max_length=120)
    cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"] = "many_to_one"


class ReportCreate(BaseModel):
    query_id: str
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=1000)


class ReportUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=1000)


class ReportOut(BaseModel):
    id: str
    query_id: str
    title: str
    description: str
    question: str
    answer: str | None
    answer_kind: str | None
    state: str
    source_name: str | None
    row_count: int | None
    owner_name: str | None
    created_at: datetime
    updated_at: datetime


class StatusUpdate(BaseModel):
    status: Literal["draft", "approved", "retired"]


# --- intent / clarification -------------------------------------------------


class TimeRange(BaseModel):
    kind: Literal["relative", "absolute", "all_time"]
    value: int | None = None
    unit: Literal["day", "week", "month", "quarter", "year"] | None = None
    start: str | None = None
    end: str | None = None
    label: str = ""


class Intent(BaseModel):
    """Versioned structured intent contract (intent-v1)."""

    version: Literal["intent-v1"] = "intent-v1"
    intent: str
    source_id: str
    metric_key: str
    metric_version: int
    dimensions: list[str] = []
    filters: dict[str, Any] = {}
    time_range: TimeRange
    sort: dict[str, str] | None = None
    limit: int | None = None
    assumptions: list[str] = []
    unsupported_parts: list[str] = []
    clarification_status: Literal["not_required", "resolved", "pending"] = "not_required"


class SystemFact(BaseModel):
    label: str
    value: str


class SystemInfoOut(BaseModel):
    """Answer payload for application/workspace questions. Never carries query results."""

    kind: str
    title: str
    facts: list[SystemFact] = []
    items: list[str] = []
    items_label: str | None = None


class ClarificationOption(BaseModel):
    id: str
    label: str
    description: str
    value: dict[str, Any]


class ClarificationOut(ORMModel):
    id: str
    query_id: str
    prompt: str
    reason: str
    options: list[ClarificationOption]
    status: str
    answer: dict[str, Any] | None


class ClarificationAnswer(BaseModel):
    option_id: str | None = None
    value: dict[str, Any] | None = None
    free_text: str | None = Field(default=None, max_length=500)


# --- query ------------------------------------------------------------------


class QueryCreate(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    conversation_id: str | None = None
    source_id: str | None = None


class ColumnResult(BaseModel):
    name: str
    label: str
    type: str


class ResultOut(BaseModel):
    status: str
    columns: list[ColumnResult] = []
    rows: list[dict[str, Any]] = []
    row_count: int = 0
    truncated: bool = False
    duration_ms: int = 0


class RecordsOut(BaseModel):
    """Describes a record or aggregate answer so the UI can state source, table and limits."""

    object_name: str
    object_label: str
    is_aggregate: bool = False
    limit: int = 0
    offset: int = 0
    filters: list[dict[str, Any]] = []
    group_by: list[str] = []
    join_object: str | None = None
    join_label: str | None = None


class ProvenanceOut(BaseModel):
    source_id: str
    source_name: str
    connection_mode: str
    freshness_label: str
    freshness_watermark: datetime | None = None
    schema_version: int
    metric_key: str = ""
    metric_name: str = ""
    metric_unit: str = "number"
    metric_version: int = 1
    metric_owner: str = ""
    metric_definition: str = ""
    object_name: str | None = None
    object_label: str | None = None
    filters: dict[str, Any] = {}
    time_range: TimeRange | None = None
    dimensions: list[str] = []
    assumptions: list[str] = []
    validation_status: str = ""
    validation_checks: list[dict[str, Any]] = []
    executed_at: datetime | None = None
    correlation_id: str
    sql: str | None = None
    sql_redacted: bool = False
    limitations: list[str] = []
    model_provider: str | None = None
    model_name: str | None = None
    model_status: str | None = None
    prompt_version: str | None = None


class ActionChange(BaseModel):
    field: str
    before: Any = None
    after: Any = None


class ActionOut(BaseModel):
    """One previewed or executed data change. `confirmation_token` is returned only once."""

    id: str
    source_id: str
    source_name: str = ""
    object_name: str
    object_label: str
    operation: Literal["create", "update", "delete"]
    status: str
    key: dict[str, Any] = {}
    changes: list[ActionChange] = []
    warnings: list[str] = []
    requires_confirmation_text: str | None = None
    confirmation_token: str | None = None
    expires_at: datetime | None = None
    executed_at: datetime | None = None
    undone_at: datetime | None = None
    undo_available: bool = False
    affected_rows: int = 0
    verified: bool | None = None
    error_code: str | None = None
    error_message: str | None = None
    correlation_id: str
    created_at: datetime


class DataColumnOut(BaseModel):
    name: str
    label: str
    data_type: str
    nullable: bool
    primary_key: bool
    has_default: bool
    sensitive: bool
    description: str | None = None


class DataObjectOut(BaseModel):
    name: str
    label: str
    kind: str
    row_estimate: int | None
    description: str | None = None
    primary_key: str | None
    writable_operations: list[str] = []
    columns: list[DataColumnOut] = []


class DataRowsOut(BaseModel):
    object: str
    primary_key: str | None
    columns: list[str]
    labels: dict[str, str]
    rows: list[dict[str, Any]]
    limit: int
    offset: int
    has_more: bool


class ActionPreviewIn(BaseModel):
    source_id: str | None = None
    object: str = Field(min_length=1, max_length=120)
    operation: Literal["create", "update", "delete"]
    key: dict[str, Any] | None = None
    values: dict[str, Any] | None = None


class ActionConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=8, max_length=200)
    confirm_text: str | None = Field(default=None, max_length=40)


class QueryOut(BaseModel):
    id: str
    conversation_id: str | None
    question: str
    state: QueryState
    decision: Decision | None
    answer: str | None
    intent: Intent | None = None
    result: ResultOut | None = None
    provenance: ProvenanceOut | None = None
    clarification: ClarificationOut | None = None
    system: SystemInfoOut | None = None
    records: RecordsOut | None = None
    action: ActionOut | None = None
    answer_kind: Literal[
        "metric_answer",
        "system_information",
        "records",
        "aggregate",
        "relationship",
        "help",
        "conversation",
        "action_preview",
        "action_result",
    ] | None = None
    error_code: str | None = None
    error_message: str | None = None
    correlation_id: str
    latency_ms: dict[str, Any] = {}
    created_at: datetime
    completed_at: datetime | None = None


class QuerySummary(BaseModel):
    id: str
    question: str
    state: str
    decision: str | None
    source_name: str | None
    metric_name: str | None
    answer_kind: str | None = None
    row_count: int | None
    freshness_label: str | None
    created_at: datetime
    user_name: str | None
    action_status: str | None = None
    action_undone: bool = False


class FeedbackIn(BaseModel):
    query_id: str
    verdict: Literal["correct", "incorrect"]
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackOut(ORMModel):
    id: str
    query_id: str
    verdict: str
    comment: str | None
    created_at: datetime


class MessageOut(ORMModel):
    id: str
    role: str
    content: str
    payload: dict[str, Any]
    created_at: datetime


class ConversationOut(ORMModel):
    id: str
    title: str
    context: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut] = []


class ConversationSummary(ORMModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class AuditEventOut(ORMModel):
    id: str
    actor_email: str | None
    action: str
    resource_type: str
    resource_id: str | None
    outcome: str
    detail: dict[str, Any]
    correlation_id: str | None
    created_at: datetime


class JobOut(ORMModel):
    id: str
    kind: str
    status: str
    progress: int
    result: dict[str, Any]
    error: str | None
    created_at: datetime
    updated_at: datetime


class OverviewOut(BaseModel):
    greeting_name: str
    source_count: int
    connected_source_count: int
    query_count_7d: int
    clarification_rate: float
    success_rate: float
    starter_questions: list[str]
    recent_queries: list[QuerySummary]
    sources: list[SourceOut]
