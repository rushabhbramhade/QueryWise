# QueryWise — System Architecture

**Version:** 1.0  
**Status:** Implementation baseline  
**Companion:** QueryWise Product Requirements Document

## 1. Architecture goals

The architecture must make QueryWise:

1. **Correctness-oriented:** intent and business meaning are resolved before query generation.
2. **Secure by default:** least privilege, tenant isolation, data minimization and server-side authorization are enforced independently of the LLM.
3. **Connector-independent:** adding a source does not require rewriting orchestration or the UI.
4. **Observable:** every query can be traced from user request through plan, validation, execution and answer.
5. **Fast without unsafe shortcuts:** cache metadata and approved plans, not authorization decisions; use background workers for non-interactive work.
6. **Honest about freshness:** a live source, a scheduled sync and an uploaded snapshot must never be presented as equivalent.
7. **Incrementally deployable:** start as a modular monolith, split services only when scaling or team ownership justifies it.

## 2. Recommended MVP stack

| Layer | Recommendation | Responsibility |
|---|---|---|
| Web | Next.js, React, TypeScript | Product UI, onboarding, chat, results and admin tools |
| UI system | Tailwind CSS + accessible component primitives | Consistent visual system and responsive components |
| API | Python + FastAPI | Authenticated application API and orchestration |
| Contracts | Pydantic | Strict request, response and AI structured-output validation |
| Application DB | PostgreSQL | Tenants, users, source configurations, semantic catalog, conversations, query metadata and audit events |
| Cache / ephemeral state | Redis | Short-lived cache, rate limits, job state and coordination |
| DB access | SQLAlchemy 2.x + driver per source | Connection lifecycle and parameterized execution |
| SQL inspection | SQLGlot + database-native validation | Parse SQL, inspect AST and handle dialect differences |
| File analytics | DuckDB or isolated PostgreSQL staging | Query uploaded CSV/XLSX/Parquet data safely |
| Background jobs | Redis-backed worker initially | Imports, schema refresh, exports and future sync jobs |
| AI | Provider adapter around one or more LLM APIs | Intent extraction, clarification wording, query planning and explanations |
| Telemetry | OpenTelemetry-compatible traces, metrics and logs | Latency, errors, model cost, connector health and audit correlation |
| Deployment | Docker; managed cloud services for pilot | Reproducible environments and controlled operations |

**MVP simplification:** use a modular monolith (one API deployable plus one worker deployable), not microservices. The module boundaries below should be enforced in code even while deployed together.

## 3. System context

```mermaid
flowchart LR
  U[Business user / Data admin] --> WEB[QueryWise Web App]
  WEB --> API[QueryWise API]
  API --> AUTH[Identity + Tenant Access]
  API --> ORCH[Query Orchestrator]
  ORCH --> SEM[Semantic Catalog]
  ORCH --> AI[LLM Provider Adapter]
  ORCH --> POLICY[Policy + SQL Validator]
  POLICY --> CONN[Connector Runtime]
  CONN --> PG[(Customer PostgreSQL)]
  CONN --> FILE[(Isolated File Workspace)]
  CONN -. later .-> SAAS[SaaS APIs / Warehouse]
  API --> APPDB[(QueryWise App PostgreSQL)]
  API --> REDIS[(Redis)]
  WORKER[Background Worker] --> CONN
  WORKER --> APPDB
  API --> OBS[Telemetry / Audit]
  ORCH --> OBS
```

The application database is separate from customer data sources. QueryWise stores tenant configuration, connection metadata, approved semantic definitions and query records. Raw customer data remains in the customer source unless an integration mode explicitly synchronizes it.

## 4. Logical modules and responsibilities

### 4.1 Web application

- Workspace and user onboarding.
- Add Data Source wizard.
- Connection status, selected objects, freshness and access scope.
- Semantic catalog review for administrators.
- Conversational workspace and clarification cards.
- Result table, chart, explanation and expandable SQL/evidence panel.
- Query history, saved reports and feedback.
- User, role and workspace settings.

The browser must never connect directly to a customer database or hold provider secrets. All source operations pass through authenticated backend APIs.

### 4.2 API and application services

- **Identity/Tenant service:** authenticate requests; resolve tenant, workspace and role; enforce tenant isolation.
- **Source registry:** persist connection references, capabilities, connection mode and allowed object scope.
- **Connector manager:** select a connector by source type and expose a common capability contract.
- **Metadata discovery:** read schemas, columns, types, keys, relationships and provider metadata.
- **Semantic catalog:** store approved metrics, dimensions, entity relationships, synonyms, owners and version history.
- **Conversation manager:** persist messages and compact structured context; maintain clarification state.
- **Query orchestrator:** coordinate intent → clarification → plan → validation → execution → result shaping.
- **Audit service:** record sensitive actions and query lineage without logging secrets or unnecessary raw data.
- **Evaluation service:** run offline benchmark cases and aggregate quality measurements.

### 4.3 AI orchestration pipeline

AI is a reasoning aid, not an authorization boundary. All model outputs are untrusted input.

1. **Request normalization:** normalize language, workspace, selected sources and explicit user filters.
2. **Authorization pre-check:** calculate the user's permitted source/object/row scope before retrieving metadata.
3. **Context retrieval:** retrieve only relevant approved tables, columns, glossary terms, metrics and relationships.
4. **Structured intent extraction:** return a Pydantic-validated intent object.
5. **Ambiguity evaluation:** deterministic checks for missing required dimensions and competing metric definitions, supplemented by an LLM where wording requires interpretation.
6. **Clarification loop:** ask the smallest question that resolves a material uncertainty; store the selected answer as structured state.
7. **Query planning:** construct a typed, source-aware plan. Reject unsupported cross-source joins unless a governed join path exists.
8. **SQL generation:** render SQL from the plan and selected dialect. Bind user values as parameters; never interpolate user text into SQL.
9. **Validation:** parse SQL, allowlist operations and objects, check joins and filters, enforce permissions, limits and cost policy, and optionally perform native dry-run/explain.
10. **Execution:** run using a least-privilege identity, read-only transaction, timeout, cancellation and row/byte limits.
11. **Result validation:** verify schema, types, truncation/partial-result status and applicable invariants. Do not infer correctness from successful execution.
12. **Answer construction:** generate a concise explanation from verified result payloads only; attach provenance, freshness, metric version and limitations.
13. **Feedback and telemetry:** persist outcome and user feedback; avoid using feedback as an automatic metric-definition change.

### 4.4 Connector runtime

Every connector implements a stable internal interface. Not every source supports SQL; the orchestrator must query connector capabilities rather than assuming SQL support.

Required connector operations:

- `test_connection()`
- `get_capabilities()`
- `discover_objects(scope)`
- `get_object_schema(object_id)`
- `get_relationships(scope)` where supported
- `estimate_query(plan)` where supported
- `execute_query(query_request)` for query-capable sources
- `start_sync(sync_config)` / `get_sync_status(job_id)` for sync-capable sources
- `revoke_or_disconnect()`

Connector metadata should include source type, provider/API version where relevant, supported auth methods, query language, pagination strategy, rate limits, incremental cursor support, CDC support, schema refresh behavior and freshness semantics.

### 4.5 Background worker

Use workers for tasks that should not block an interactive request:

- File parsing, profiling and import.
- Schema refresh and drift detection.
- SaaS synchronization and incremental refresh in later phases.
- Large exports.
- Scheduled reports.
- Benchmark suites and regression evaluation.

Jobs must be idempotent where possible, have bounded retries with backoff, expose status and failure reason, and support cancellation when applicable.

## 5. Integration modes

| Mode | Where records live | QueryWise behavior | Freshness displayed |
|---|---|---|---|
| Direct read-only database | Customer database | Query live through connector | Live-at-query-time, with source timestamp where available |
| Cloud warehouse | Customer warehouse | Query approved datasets/views | Warehouse freshness / ingestion metadata |
| OAuth/API direct | SaaS provider | Fetch supported objects with pagination and provider limits | Provider response time or last successful fetch |
| Scheduled/incremental sync | Customer-selected destination | Query synchronized analytical data | Last successful sync and lag |
| File import | Isolated QueryWise workspace | Query imported snapshot | Upload/import timestamp |
| Private network agent | Customer private network | Securely broker approved requests | Connection and source freshness metadata |

Never label a replicated dataset as live. For SaaS sources, cross-source analysis should generally use a governed analytical destination rather than ad-hoc joins across live APIs.

## 6. Data domains and key entities

Minimum application-side entities:

- `tenant`, `workspace`, `user`, `membership`, `role`, `permission_policy`
- `data_source`, `source_secret_ref`, `source_scope`, `source_capability`
- `schema_snapshot`, `data_object`, `column_metadata`, `relationship_metadata`
- `semantic_model`, `metric_definition`, `dimension_definition`, `entity_definition`, `glossary_term`, `definition_approval`
- `conversation`, `message`, `conversation_context`, `clarification`, `clarification_option`
- `query_request`, `intent_plan`, `query_plan`, `generated_query`, `query_execution`, `query_result_metadata`
- `saved_report`, `scheduled_job`, `sync_job`, `file_import`
- `feedback`, `audit_event`, `evaluation_case`, `evaluation_run`

Every tenant-owned record must carry a tenant/workspace boundary and be checked server-side. Add database constraints and row-level protection where appropriate; do not rely only on frontend filtering.

### Query provenance record

For every answer, retain enough information to explain and reproduce it without retaining unnecessary raw data:

- request/conversation ID and correlation ID
- tenant and user IDs
- selected source IDs and connection mode
- schema snapshot version
- semantic catalog version and metric definition IDs
- structured intent and clarification choices
- generated SQL or source query (subject to policy)
- validation outcome and policy version
- execution timestamp, duration, row count and truncation flag
- data freshness/sync watermark
- model/provider and prompt/template version
- result hash or safe result metadata where suitable
- answer limitations and feedback status

Never store credentials, tokens or full sensitive result payloads in ordinary logs.

## 7. Core request sequence

```mermaid
sequenceDiagram
  participant User
  participant Web
  participant API
  participant Auth as Access Policy
  participant Sem as Semantic Catalog
  participant LLM
  participant Guard as SQL Guard
  participant DB as Source Connector
  User->>Web: Ask natural-language question
  Web->>API: POST /queries
  API->>Auth: Authorize workspace and data scope
  Auth-->>API: Allowed sources/objects/row policy
  API->>Sem: Retrieve relevant approved context
  Sem-->>API: Schema + metrics + relationships
  API->>LLM: Extract structured intent
  LLM-->>API: Intent JSON
  API->>API: Validate intent and ambiguity
  alt Material ambiguity exists
    API-->>Web: Clarification required + options
    Web-->>User: Ask targeted question
    User->>Web: Select answer / add detail
    Web->>API: POST clarification response
    API->>API: Update structured conversation context
  end
  API->>LLM: Build query plan / SQL
  LLM-->>API: Structured plan and SQL candidate
  API->>Guard: Parse + policy + semantic validation
  Guard-->>API: Approved or rejected with reason
  API->>DB: Execute with read-only limits
  DB-->>API: Result + execution metadata
  API->>API: Validate result and build provenance
  API-->>Web: Answer + data + source/freshness/evidence
  Web-->>User: Render narrative, chart, table and details
```

## 8. API surface (illustrative)

Use versioned REST endpoints. All endpoints require authentication except explicitly public health endpoints. Apply tenant authorization on the server.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/sources` | Create source configuration using a secret reference or OAuth flow |
| POST | `/api/v1/sources/{id}/test` | Test connectivity |
| GET | `/api/v1/sources` | List authorized sources |
| GET | `/api/v1/sources/{id}/objects` | List discovered and permitted objects |
| POST | `/api/v1/sources/{id}/refresh-schema` | Queue schema refresh |
| POST | `/api/v1/files/imports` | Start file import |
| GET | `/api/v1/jobs/{id}` | Get import/sync job status |
| GET/POST | `/api/v1/semantic-models` | Read/update semantic models |
| POST | `/api/v1/queries` | Start a natural-language query |
| POST | `/api/v1/queries/{id}/clarifications` | Submit a clarification choice |
| GET | `/api/v1/queries/{id}` | Fetch query state/result/provenance |
| POST | `/api/v1/queries/{id}/cancel` | Cancel a running query |
| GET | `/api/v1/conversations` | List conversation history |
| POST | `/api/v1/feedback` | Submit answer feedback |
| GET | `/api/v1/audit-events` | Authorized audit search |

Use idempotency keys for operations that create imports, syncs or other jobs. Paginate collections. Return stable error codes and correlation IDs. Never return saved credentials in API responses.

## 9. Security boundaries

- Browser: no source credentials, no direct database access, no model-provider secret.
- API: authentication, authorization, tenant boundary and request validation.
- Secret store: encrypted source credentials and OAuth tokens; use cloud KMS/secrets manager in deployed environments.
- Connector: outbound TLS, allowlisted host/network policy, strict timeouts and least privilege.
- SQL guard: AST and policy enforcement; block write/DDL/admin/multi-statement queries in MVP.
- Database: read-only role, schema/table allowlist, RLS where applicable, statement timeout and resource constraints.
- LLM provider: send only relevant minimum context; redact or omit sensitive values; document provider retention/training terms.
- Audit: record who connected, changed permissions, ran a query, exported data or disconnected a source.

Threats to explicitly test: cross-tenant access, prompt injection in database text, SQL injection, credential leakage, SSRF through connection hosts, OAuth token theft, API rate-limit abuse, unbounded query costs, malicious uploaded files, stale authorization on cached results, and accidental sensitive-data exposure in logs or model prompts.

## 10. Performance and reliability design

- Cache schema and approved semantic metadata with version-based invalidation.
- Use per-source connection pools with maximum size, acquisition timeout and health checks.
- Apply query timeout, row/byte cap and cancellation.
- Cache results only when authorization, tenant, filter values and freshness are part of the cache key; re-check permissions before returning cached data.
- Keep interactive query paths synchronous only for bounded work; move ingestion and heavy sync to workers.
- Stream status/progress; stream result rows only when the source and UI can safely support it.
- Use model routing by task complexity and structured outputs; do not make unnecessary sequential LLM calls.
- Record p50/p95/p99 latencies by stage, not only end-to-end latency.
- Define service objectives after measuring pilot workload; don't promise response times before representative load testing.

## 11. Deployment topology

**MVP:**

- Web frontend deployment.
- FastAPI deployment.
- Worker deployment.
- Managed application PostgreSQL.
- Managed Redis.
- Secret manager/KMS.
- Object storage for controlled file staging and exports.
- Observability collector and dashboards.

Use separate development, staging and production environments. Production source credentials must never be copied to local development. Use infrastructure-as-code when deployment configuration becomes non-trivial.

## 12. Suggested build order

1. Repository skeleton, auth, tenant context and CI.
2. Source registry, secret references and PostgreSQL read-only connector.
3. Schema discovery and metadata snapshot.
4. Semantic catalog and admin approval.
5. Structured intent and clarification state machine.
6. SQL generation, AST/policy checks and bounded execution.
7. Result UI, provenance and query history.
8. File import and isolated query path.
9. Golden benchmark, security tests, load test and pilot.
10. SaaS/API connector framework and sync infrastructure after MVP evidence.

## 13. Architecture decisions to revisit

- Which identity provider and tenant model will be used?
- Will uploaded files be queried in isolated DuckDB processes or staged into PostgreSQL?
- Which cloud provider and regions are required by pilot customers?
- Which LLM providers are acceptable under data-processing and retention requirements?
- Is an external connector framework (Airbyte) required for the first SaaS integrations, or should one narrow connector be native?
- What are the initial limits for query duration, rows, bytes, concurrency and cost?

Do not add microservices, a vector database or a complex agent framework until an evidenced requirement justifies the operational cost.
