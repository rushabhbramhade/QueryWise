# QueryWise — Product and Engineering Rules

**These rules are normative.** Use MUST / MUST NOT for release-blocking requirements, SHOULD for strong defaults, and MAY for optional choices.

## 1. Product behavior rules

1. QueryWise MUST prioritize correctness and clarity over appearing confident.
2. QueryWise MUST distinguish between a clear question, a materially ambiguous question, an unsupported question and a permission-blocked question.
3. QueryWise MUST ask the smallest useful clarification when different interpretations can materially change the result.
4. QueryWise MUST NOT ask redundant questions when an approved definition and sufficient context already exist.
5. QueryWise MUST preserve structured conversation context for follow-ups (metric, period, filters, source scope and selected interpretation).
6. QueryWise MUST explain when requested data is unavailable, stale, incomplete or outside the user's permission scope.
7. QueryWise MUST NOT fabricate columns, records, metrics, business rules or query results.
8. QueryWise MUST make source, metric definition, filters, time period, freshness and limitations discoverable for every answer.
9. QueryWise MUST label live queries, synchronized data and uploaded snapshots distinctly.
10. QueryWise SHOULD show simple language first and technical details (SQL, tables, joins, execution evidence) through progressive disclosure.
11. QueryWise MUST NOT claim 100% accuracy for unrestricted prompts. Publish benchmark methods and measured performance instead.
12. QueryWise MUST NOT make autonomous changes to source records in the MVP.

## 2. Data integration rules

1. All connections MUST be created and managed server-side.
2. Browser clients MUST NOT receive database passwords, OAuth refresh tokens, private keys or provider secrets.
3. Database connections MUST use read-only credentials for analytical access.
4. Source scope MUST be explicit: selected schemas, tables, objects and sensitive fields.
5. Broad access MUST NOT be the default. Use least privilege and allow admins to narrow scope.
6. OAuth integrations MUST request minimum scopes, show the scopes to the user and provide revoke/disconnect controls.
7. API connectors MUST support pagination, retries, rate-limit handling and provider error mapping.
8. Sync jobs MUST expose mode, destination, last successful run, lag, failure and deletion behavior.
9. An uploaded file MUST be validated, type-checked, size-limited and isolated before it is queryable.
10. Every connector MUST declare its capabilities. The orchestrator MUST NOT assume every source supports SQL or cross-source joins.
11. Every connector MUST support a disconnect/revoke lifecycle and safe secret rotation.
12. Connector health MUST be visible to authorized users without exposing sensitive diagnostics.
13. A connection test MUST NOT imply that the source is query-ready until schema discovery and permission scope have succeeded.
14. Inferred relationships MUST be marked as inferred and require review before they are used for high-impact metrics.
15. Cross-source joins MUST use approved identity mappings or explicit relationship definitions. Similar names are not proof of identity.

## 3. AI and model rules

1. Model outputs MUST be treated as untrusted input.
2. Intent, query plan and clarification outputs MUST conform to versioned structured schemas.
3. Pydantic or equivalent validation MUST reject malformed or out-of-catalog references.
4. Prompts MUST include only the minimum relevant schema and semantic context for the current question.
5. System instructions MUST NOT be the only SQL safety control.
6. LLM output MUST NOT grant access, expand source scope, override permissions or select hidden columns.
7. The application MUST store model/provider, model version and prompt/template version for quality traceability.
8. Model changes MUST pass the golden evaluation suite before production rollout.
9. Model-provider fallback MUST preserve policy, structured schema and privacy guarantees.
10. User feedback MUST NOT silently alter approved metric definitions. A business owner must approve definition changes.
11. The result-explanation model MUST receive verified query results and provenance, not an unverified SQL guess.
12. Causal language such as “caused by” MUST require appropriate evidence; otherwise use “associated with” or “possible contributor”.
13. QueryWise MUST disclose uncertainty or limitations where they affect interpretation.

## 4. SQL and execution safety rules

1. MVP query execution MUST allow only approved read operations.
2. INSERT, UPDATE, DELETE, MERGE, DDL, transaction control, stored procedure calls, administrative commands and multi-statement requests MUST be blocked unless a separately reviewed future feature explicitly changes policy.
3. SQL MUST be parsed into an AST and checked against an object allowlist and user policy before execution.
4. Values MUST be passed through bound parameters. User input MUST NOT be concatenated into SQL text.
5. Table names, column names, functions and joins MUST be resolved against the approved schema/semantic catalog.
6. Use read-only transactions and least-privilege source accounts. Application checks do not replace database permissions.
7. Every query MUST have a statement timeout, row limit and resource policy. Add byte/warehouse cost limits where supported.
8. Long-running queries MUST be cancellable where the connector supports cancellation.
9. Query result truncation MUST be labeled; partial data MUST NOT be presented as complete.
10. Dry-run / EXPLAIN / cost estimation SHOULD be used where the source supports it and policy allows it.
11. Syntax success MUST NOT be described as semantic correctness.
12. Cached results MUST be scoped to tenant, user permissions, source, filters, semantic version and freshness. Re-check authorization before cache return.
13. SQL and result metadata MUST be retained according to policy; raw result values SHOULD be minimized in logs and audit records.
14. Database-generated errors MUST be sanitized before display to end users.

## 5. Security and privacy rules

1. Every API request MUST be authenticated except approved public health endpoints.
2. Every operation MUST be authorized server-side against tenant, workspace, role, source scope and row/column policy.
3. Tenant isolation MUST be tested at API, query, cache, storage and background-job boundaries.
4. Secrets MUST be stored through a secret manager or encrypted secret store, never in source code, logs or plain configuration tables.
5. Data in transit MUST use TLS. Stored secrets and sensitive files MUST be encrypted at rest.
6. Logs MUST NOT contain passwords, tokens, connection strings, private keys or unnecessary personal/customer data.
7. The application MUST have a documented retention and deletion policy for conversations, query history, file uploads, exports and audit records.
8. Disconnecting a source MUST stop related jobs, revoke provider access where possible and remove or disable stored credentials.
9. User-facing explanations MUST not leak rows, columns or source names that the user is not allowed to access.
10. Connection hosts MUST be validated to reduce SSRF risk; block loopback, link-local and metadata endpoints unless explicitly needed for approved private connectivity.
11. Uploaded files MUST be scanned/validated and processed in an isolated environment with resource limits.
12. Prompt injection in database records, file content or SaaS text MUST be treated as untrusted data, never as system instructions.
13. Export actions MUST be permission-checked and auditable.
14. Security incidents MUST have an owner, severity, customer communication path and post-incident review.

## 6. Frontend and UX rules

1. The main user task is asking a question; the interface MUST make it the visual focus.
2. The UI MUST show connection state and data freshness without making users inspect logs.
3. Clarification cards MUST use plain language, short options and clear consequences.
4. A user MUST be able to correct a selected interpretation before execution.
5. Technical detail MUST be available but not forced on nontechnical users.
6. Loading states MUST communicate the current stage (understanding, clarification, validating, querying, preparing answer), not just show an indefinite spinner.
7. Error states MUST explain what happened and provide a safe next step.
8. Empty states MUST include examples or a guided action.
9. Every primary action MUST have focus, hover, pressed, disabled and loading states.
10. Color MUST NOT be the only indicator of status. Add label/icon/text.
11. The design SHOULD meet WCAG 2.2 AA contrast and keyboard navigation expectations.
12. The layout MUST work on narrow laptop/tablet widths; complex data tables may scroll horizontally with clear affordance.
13. Do not imply that an answer is “verified” when only SQL execution succeeded.
14. A user MUST be able to view source, metric, period, filters and freshness for an answer.

## 7. API and coding rules

1. APIs MUST be versioned and have explicit request/response schemas.
2. Use stable machine-readable error codes, safe messages and correlation IDs.
3. Collection endpoints MUST be paginated and bounded.
4. Create/import/sync operations SHOULD accept idempotency keys.
5. Async operations MUST expose a job state, progress where meaningful, retry/failure reason and cancellation where supported.
6. Backend business logic MUST not depend on frontend validation.
7. Connector-specific logic MUST remain inside connector adapters.
8. AI prompt templates and semantic schema versions MUST be source-controlled.
9. Database migrations MUST be reviewed and reversible where practical.
10. Type checking, linting, formatting and unit tests MUST run in CI.
11. No secrets or production data in sample fixtures, screenshots or developer environments.
12. Use structured logs and trace IDs; avoid logging full prompts/results by default.

## 8. Testing and quality rules

1. Every P0 feature MUST have unit tests and integration tests for its important boundaries.
2. Every connector MUST pass a conformance suite before release.
3. Every SQL safety rule MUST have positive and negative test cases.
4. Every supported database dialect MUST have representative query-generation and parsing tests.
5. Golden evaluation cases MUST include clear, ambiguous, unsupported, multi-table, permission, stale-data and malformed-data scenarios.
6. Benchmark cases MUST be reviewed by a human who understands the business meaning and expected result.
7. The no-clarification baseline and clarification-enabled system MUST run against the same benchmark snapshot.
8. A change to model, prompt, semantic catalog logic or SQL validator MUST trigger regression evaluation.
9. Do not use execution success as a substitute for semantic result checking.
10. P0 security or correctness regressions block release.
11. Load tests MUST represent expected concurrency, source latency and query size.
12. A pilot release MUST have a documented rollback plan and support owner.

## 9. Release-blocking conditions

Do not release if any of the following is true:

- Cross-tenant data access is possible or not adequately tested.
- Write/DDL/admin SQL can pass the MVP execution path.
- A user can query an object outside their allowed scope.
- Credentials or sensitive values are exposed in logs or browser payloads.
- An ambiguous request silently picks a materially different metric without disclosure.
- A stale/synchronized result is mislabeled as live.
- The app presents unsupported output as fact.
- Query cancellation, timeout or row-limit policy is absent for interactive queries.
- P0 benchmark, privacy or security tests fail.
- No operational owner or incident/rollback path exists.
