export type Role = "owner" | "admin" | "analyst" | "business_user";

export interface User {
  id: string;
  name: string;
  email: string;
  role: Role;
  tenant_id: string;
}

export interface Tenant {
  id: string;
  name: string;
  slug: string;
}

export interface Session {
  token: string;
  user: User;
  tenant: Tenant;
  permissions: string[];
}

export interface Source {
  id: string;
  name: string;
  connector_type: string;
  connection_mode: string;
  status: string;
  dialect: string;
  freshness_mode: string;
  freshness_watermark: string | null;
  last_tested_at: string | null;
  last_schema_refresh_at: string | null;
  schema_version: number;
  capabilities: Record<string, unknown>;
  object_count: number;
  allowed_object_count: number;
}

export interface Column {
  id: string;
  name: string;
  data_type: string;
  nullable: boolean;
  is_primary_key: boolean;
  sensitivity: string;
  is_excluded: boolean;
}

export interface DataObject {
  id: string;
  name: string;
  schema_name: string;
  kind: string;
  row_estimate: number | null;
  is_allowed: boolean;
  columns: Column[];
}

export interface Metric {
  id: string;
  key: string;
  business_name: string;
  description: string;
  synonyms: string[];
  unit: string;
  grain: string;
  owner: string;
  status: string;
  version: number;
  dialect: string;
  dimensions: Record<string, { label?: string; sql?: string; type?: string }>;
  parameters: Record<string, unknown>;
  notes: string | null;
}

export interface GlossaryTerm {
  id: string;
  term: string;
  synonyms: string[];
  description: string;
  metric_key: string | null;
  owner: string;
  status: string;
  version: number;
}

export interface Relationship {
  id: string;
  left_object: string;
  left_column: string;
  right_object: string;
  right_column: string;
  cardinality: string;
  origin: string;
  confidence: number | null;
  approval_status: string;
}

export interface Catalog {
  metrics: Metric[];
  glossary: GlossaryTerm[];
  relationships: Relationship[];
}

export interface TimeRange {
  kind: string;
  value: number | null;
  unit: string | null;
  start: string | null;
  end: string | null;
  label: string;
}

export interface Intent {
  version: string;
  intent: string;
  source_id: string;
  metric_key: string;
  metric_version: number;
  dimensions: string[];
  filters: Record<string, unknown>;
  time_range: TimeRange;
  sort: { field: string; direction: string } | null;
  limit: number | null;
  assumptions: string[];
  unsupported_parts: string[];
  clarification_status: string;
}

export interface ClarificationOption {
  id: string;
  label: string;
  description: string;
  value: Record<string, unknown>;
}

export interface Clarification {
  id: string;
  query_id: string;
  prompt: string;
  reason: string;
  options: ClarificationOption[];
  status: string;
  answer: Record<string, unknown> | null;
}

export interface ResultColumn {
  name: string;
  label: string;
  type: string;
}

export interface QueryResult {
  status: string;
  columns: ResultColumn[];
  rows: Record<string, unknown>[];
  row_count: number;
  truncated: boolean;
  duration_ms: number;
}

export interface RecordFilter {
  column: string;
  operator: string;
  value: string;
}

export interface Records {
  object_name: string;
  object_label: string;
  join_object: string | null;
  filters: RecordFilter[];
  group_by: string[];
  limit: number;
  is_aggregate: boolean;
  explanation: string;
}

export interface ActionChange {
  field: string;
  before: unknown;
  after: unknown;
}

export type ActionOperation = "create" | "update" | "delete";
export type ActionStatus = "PREVIEW" | "EXECUTED" | "FAILED" | "CANCELLED" | "EXPIRED";

export interface ActionInfo {
  id: string;
  source_id: string;
  source_name: string;
  object_name: string;
  object_label: string;
  operation: ActionOperation;
  status: ActionStatus;
  key: Record<string, unknown>;
  changes: ActionChange[];
  affected_rows: number;
  verified: boolean | null;
  warnings: string[];
  error_code: string | null;
  error_message: string | null;
  requires_confirmation_text: string | null;
  confirmation_token: string | null;
  expires_at: string;
  executed_at: string | null;
  undone_at: string | null;
  undo_available: boolean;
  correlation_id: string;
  created_at: string;
}

export interface DataTableColumn {
  name: string;
  label: string;
  data_type: string;
  nullable: boolean;
  primary_key: boolean;
  has_default: boolean;
  sensitive: boolean;
  description: string | null;
}

export interface DataTable {
  name: string;
  label: string;
  kind: string;
  row_estimate: number | null;
  description: string | null;
  primary_key: string | null;
  writable_operations: string[];
  columns: DataTableColumn[];
}

export interface DataTableRows {
  object: string;
  primary_key: string | null;
  columns: string[];
  labels: Record<string, string>;
  rows: Record<string, unknown>[];
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface Report {
  id: string;
  query_id: string;
  title: string;
  description: string;
  question: string;
  answer: string | null;
  answer_kind: string | null;
  state: string;
  source_name: string | null;
  row_count: number | null;
  owner_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface Provenance {
  source_id: string;
  source_name: string;
  connection_mode: string;
  freshness_label: string;
  freshness_watermark: string | null;
  schema_version: number;
  metric_key: string;
  metric_name: string;
  metric_unit: string;
  metric_version: number;
  metric_owner: string;
  metric_definition: string;
  filters: Record<string, unknown>;
  time_range: TimeRange | null;
  dimensions: string[];
  assumptions: string[];
  validation_status: string;
  validation_checks: { name: string; passed: boolean; detail: string }[];
  executed_at: string | null;
  correlation_id: string;
  sql: string | null;
  sql_redacted: boolean;
  object_name: string | null;
  object_label: string | null;
  limitations: string[];
  model_provider: string | null;
  model_name: string | null;
  model_status: string | null;
  prompt_version: string | null;
}

export type QueryState =
  | "RECEIVED"
  | "AUTHORIZED"
  | "CONTEXT_RETRIEVED"
  | "INTENT_READY"
  | "CLARIFICATION_REQUIRED"
  | "CLARIFICATION_RECEIVED"
  | "UNSUPPORTED"
  | "NOT_SUPPORTED"
  | "DENIED"
  | "PLAN_READY"
  | "SQL_CANDIDATE"
  | "VALIDATING"
  | "REJECTED"
  | "READY_TO_EXECUTE"
  | "RUNNING"
  | "SUCCEEDED"
  | "PARTIAL"
  | "FAILED"
  | "TIMED_OUT"
  | "CANCELLED"
  | "RESULT_VALIDATED"
  | "ANSWER_READY"
  | "ACTION_REQUIRED"
  | "DELIVERED";

export type AnswerKind =
  | "metric_answer"
  | "records"
  | "aggregate"
  | "relationship"
  | "system_information"
  | "help"
  | "conversation"
  | "action_preview";

export interface SystemFact {
  label: string;
  value: string;
}

export interface SystemInfo {
  kind: string;
  title: string;
  facts: SystemFact[];
  items: string[];
  items_label: string | null;
}

export interface QueryOut {
  id: string;
  conversation_id: string | null;
  question: string;
  state: QueryState;
  decision: "CLEAR" | "AMBIGUOUS" | "UNSUPPORTED" | "NOT_SUPPORTED" | "DENIED" | null;
  answer: string | null;
  intent: Intent | null;
  result: QueryResult | null;
  provenance: Provenance | null;
  clarification: Clarification | null;
  system: SystemInfo | null;
  records: Records | null;
  action: ActionInfo | null;
  answer_kind: AnswerKind | null;
  error_code: string | null;
  error_message: string | null;
  correlation_id: string;
  latency_ms: Record<string, number>;
  created_at: string;
  completed_at: string | null;
}

export interface QuerySummary {
  id: string;
  question: string;
  state: string;
  decision: string | null;
  source_name: string | null;
  metric_name: string | null;
  answer_kind: AnswerKind | null;
  row_count: number | null;
  freshness_label: string | null;
  created_at: string;
  user_name: string | null;
  action_status: string | null;
  action_undone: boolean;
}

export interface Overview {
  greeting_name: string;
  source_count: number;
  connected_source_count: number;
  query_count_7d: number;
  clarification_rate: number;
  success_rate: number;
  starter_questions: string[];
  recent_queries: QuerySummary[];
  sources: Source[];
}

export interface Job {
  id: string;
  kind: string;
  status: string;
  progress: number;
  result: Record<string, unknown>;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuditEvent {
  id: string;
  actor_email: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: string;
  detail: Record<string, unknown>;
  correlation_id: string | null;
  created_at: string;
}

export interface Message {
  id: string;
  role: string;
  content: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  context: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  messages: Message[];
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}
