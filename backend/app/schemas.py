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


class ProvenanceOut(BaseModel):
    source_id: str
    source_name: str
    connection_mode: str
    freshness_label: str
    freshness_watermark: datetime | None = None
    schema_version: int
    metric_key: str
    metric_name: str
    metric_unit: str
    metric_version: int
    metric_owner: str
    metric_definition: str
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
    answer_kind: Literal["metric_answer", "system_information"] | None = None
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
    row_count: int | None
    freshness_label: str | None
    created_at: datetime
    user_name: str | None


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
