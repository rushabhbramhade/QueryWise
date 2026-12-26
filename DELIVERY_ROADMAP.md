# QueryWise — Delivery Roadmap

**Roadmap style:** capability-based, not calendar-based. Commit dates only after team estimates, connector access and pilot validation.

## Guiding strategy

Build one complete, secure, measurable workflow before broadening connector coverage. A narrow product that can correctly answer a defined set of business questions is more valuable than a large connector gallery that produces unverified output.

## Phase 0 — Product and technical foundation

**Objective:** Remove foundational uncertainty and create a buildable baseline.

### Deliverables
- Confirm first target user and first domain (recommended: e-commerce/business operations sample data).
- Agree on the first 4–6 supported business metrics and their definitions.
- Create monorepo/repository structure, local development setup and CI.
- Select identity/tenant model and secret management approach.
- Define structured intent, clarification and query result schemas.
- Define source connector interface and initial PostgreSQL connector scope.
- Create a manually reviewed initial benchmark plan.
- Approve visual design tokens and core screen flows.

### Exit gate
- Architecture and data-flow review approved.
- Threat model and source access pattern reviewed.
- No unresolved blocker around read-only access, tenant separation or LLM data handling.
- Team can run frontend, API, worker and app database locally.

## Phase 1 — Secure single-source MVP

**Objective:** A user can connect one PostgreSQL database, understand its schema, ask a supported question, clarify ambiguity and receive a bounded, explainable answer.

### Scope
1. Authentication, workspace and roles (admin/member minimum).
2. PostgreSQL direct connection using a read-only credential and TLS.
3. Connection test, schema discovery and explicit object selection.
4. Schema snapshot/versioning and relationship metadata.
5. Basic semantic catalog with glossary terms and approved metric definitions.
6. Structured intent extraction and deterministic ambiguity checks.
7. Clarification UI and persistent structured conversation context.
8. SQL generation, AST parsing, allowlist and safety checks.
9. Read-only query execution with timeout, row cap and cancellation where supported.
10. Results table, narrative summary, source/freshness details and optional SQL panel.
11. Query history, feedback and audit events.
12. Golden benchmark and no-clarification baseline.

### Explicitly out of scope
- Universal database support.
- General SaaS integrations and multi-source joins.
- Unrestricted write operations.
- Automated metric-definition changes.
- Complex enterprise SSO/private network agent.

### Exit gate
- All Phase 1 acceptance criteria pass.
- No P0 security, tenant-isolation or semantic correctness defects.
- Write/DDL/admin SQL is blocked by application policy and source permissions.
- Every answer exposes metric, filters, source, execution timestamp and freshness status.
- Benchmark demonstrates measurable results for the supported domain; methodology and limitations are documented.

## Phase 2 — Files, usability and pilot hardening

**Objective:** Support smaller teams without a database administrator and improve the quality of everyday usage.

### Deliverables
- CSV and XLSX upload with preview, type inference, validation and isolated storage.
- Import status, size limits, failure recovery and deletion controls.
- Starter questions generated from approved metadata.
- Improved semantic catalog review and glossary management.
- Saved queries/reports and follow-up questions.
- CSV export with access checks and audit event.
- Better empty, loading, timeout, permission and unsupported-data states.
- Accessibility review and responsive behavior.
- Operational dashboards for API, LLM, database and query pipeline.
- Pilot support, incident process, backup/restore and rollback plan.

### Exit gate
- File upload threats and resource exhaustion tests pass.
- Users can distinguish file snapshot freshness from live database queries.
- A small pilot cohort completes onboarding and first query without engineering intervention for the expected happy path.
- Product analytics capture activation, clarification outcomes, query errors and user feedback without logging sensitive data.

## Phase 3 — First SaaS integration and governed synchronization

**Objective:** Demonstrate value beyond a single database with one useful business platform.

### Recommended first choice
Choose **one** of Shopify, HubSpot or Salesforce based on the first pilot customer. Avoid building three connectors in parallel.

### Deliverables
- OAuth consent flow with minimal scopes and visible scope summary.
- Token encryption, refresh, revocation and disconnect behavior.
- Provider-specific pagination, rate-limit handling and webhook/polling behavior as appropriate.
- Sync pipeline to a designated analytical destination for cross-source analysis.
- Incremental sync where provider capabilities allow; idempotent jobs and retry policy.
- Clear last-successful-sync, lag, failed-record and deletion semantics.
- Canonical entity mapping for the first cross-source use case.
- Admin approval of joins and business metrics.

### Exit gate
- Connector conformance tests pass.
- Provider permission and token lifecycle are tested.
- Sync lag and incomplete data are visible to users.
- Cross-source answers only use approved entity mappings and documented metric logic.
- No unsupported live join is implied by the UX.

## Phase 4 — Scale, reliability and enterprise controls

**Objective:** Make the product robust for larger teams and more complex data environments.

### Candidate deliverables
- Additional SQL databases and warehouses based on customer demand.
- Additional SaaS integrations through a connector framework.
- Private network connector/agent with outbound-only secure channel.
- SSO/SCIM where required by enterprise customers.
- Advanced role, row and column policies.
- Customer-managed keys or deployment options if required.
- dbt/MetricFlow semantic integration after internal semantic model is stable.
- Warehouse cost estimation, dry runs and workload governance.
- Disaster recovery, regional hosting and formal retention controls.
- Formal security assessment and compliance readiness work as justified by target customers.

### Exit gate
- Enterprise threat model approved.
- Capacity and cost envelope validated with representative workloads.
- Disaster recovery and incident exercises completed.
- Source and model changes have regression/rollback paths.

## Workstream dependencies

| Workstream | Depends on | Can proceed in parallel with |
|---|---|---|
| Frontend shell and design system | Design tokens, route map, API contract draft | Auth and API foundation |
| Source connection | Secret handling, tenant model, connector contract | Frontend integration wizard |
| Schema/semantic catalog | Source connection and metadata model | Chat UI shell |
| Clarification engine | Intent schema, semantic catalog | Design of clarification cards |
| SQL generation/guard | Intent schema, connector capabilities, permissions | Query result UI |
| Evaluation | Domain dataset, approved expected answers | Most implementation work |
| File import | Storage isolation and type validation | Pilot hardening |
| SaaS sync | Connector contract, destination, canonical IDs | Enterprise UX discovery |

## Definition of done (applies to every phase)

- Requirements and acceptance criteria are linked to tickets.
- API contracts and schema migrations are reviewed.
- Unit, integration and negative tests pass.
- Security and privacy impact is reviewed.
- Logs/metrics/traces and audit needs are covered.
- UI includes empty, loading, success, partial, error and permission states as relevant.
- User-facing copy is clear and does not overclaim.
- Documentation and runbooks are updated.
- Feature flags/rollback are available for risky releases.
- Product owner and engineering owner sign off on the exit gate.

## MVP release checklist

- [ ] Auth and workspace isolation.
- [ ] PostgreSQL connection using a read-only role.
- [ ] TLS and secret storage.
- [ ] Schema discovery and object allowlist.
- [ ] Admin-approved glossary/metrics.
- [ ] Structured intent with versioned Pydantic schema.
- [ ] Clarification when material ambiguity exists.
- [ ] No unnecessary clarification when intent is clear.
- [ ] SQL AST validation and write/DDL blocking.
- [ ] Query timeout, row limit and cancellation policy.
- [ ] Results with provenance and freshness.
- [ ] Query history and audit records.
- [ ] Golden benchmark and baseline comparison.
- [ ] Tenant-isolation and security tests.
- [ ] Operational dashboard and rollback owner.

## Suggested team ownership

| Role | Owns |
|---|---|
| Product owner | Scope, user problems, definitions, acceptance and release gates |
| Tech lead | Architecture, API contracts, quality and technical decisions |
| Backend engineer | Connectors, orchestration, SQL guard, data model and API |
| AI/ML engineer | Intent extraction, ambiguity logic, model evaluation and prompt versions |
| Frontend engineer | Design system, integration wizard, conversational UX and result views |
| Designer | Interaction flows, visual system, accessibility and usability testing |
| QA / security | Test plans, connector conformance, regression, threat testing and release evidence |

A small team may combine roles, but ownership must still be explicit.
