# QueryWise

QueryWise answers business questions from governed data. You ask in plain language. It
either answers with evidence, asks one clarifying question, explains why a question is out
of scope, or refuses a request that would change data.

This repository holds the Phase 1 MVP: a FastAPI backend with a semantic layer and a SQL
guard, plus a React workspace UI. The specifications in this folder are the source of truth;
the code implements them.

## What works today

- **Plain-language questions** mapped to approved metrics in the semantic catalog.
- **Five decision classes**: `CLEAR`, `AMBIGUOUS`, `UNSUPPORTED` (a business concept the
  catalog cannot answer), `NOT_SUPPORTED` (a product capability that does not exist yet) and
  `DENIED` (a policy refusal). The first four come from `AI_BEHAVIOR_POLICY.md`; `NOT_SUPPORTED`
  is the Phase 1 extension that keeps "we cannot measure that" separate from "we do not do that".
- **One clarifying question** when a phrase matches competing metric definitions, with the
  answer recorded on the query.
- **Provenance for every answer**: metric name and version, source, freshness, filters,
  row count, validation checks, interpretation mode, correlation ID, assumptions and
  limitations.
- **Read-only execution**: every generated statement is parsed, checked against approved
  objects and columns, clamped to a row cap, and run with a statement timeout.
- **Workspace isolation and roles**: owner, admin, analyst and business user. Permissions
  are enforced server-side on every request.
- **Audit log and query history** with outcome, metric version, freshness and actor.
- **Saved questions** (reports) that re-run with current permissions and freshness.
- **Questions about the workspace itself** — which database is connected, whether the source
  is healthy, which tables and metrics are approved, what the product can do. Answered from
  configuration with no SQL, no row access and no secrets.
- **Optional NVIDIA Nemotron interpretation** for phrasing the rules engine does not cover.
  The model returns a proposal that is validated against the catalog; it never writes SQL.
- **Voice input** in the composer, using the browser Speech API. The transcript lands in the
  same input box as typed text, so it can be corrected before it is sent.

## Quickstart

Requirements: Python 3.11+, Node 18+.

### Backend

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload --port 8000
```

The first start creates the application database, builds a demo commerce dataset and seeds
two workspaces (Acme Commerce and Globex Retail). Data lives in `backend/var/` and is
git-ignored.

### Frontend

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to :8000
```

For a single-origin deployment, build the UI and let the API serve it:

```bash
cd frontend && npm run build
cd ../backend && .venv/bin/uvicorn app.main:app --port 8000   # serves frontend/dist
```

### Running it

```bash
./scripts/serve.sh start      # API + built UI on :12000, mirrored on :12001
./scripts/serve.sh status
./scripts/serve.sh logs
./scripts/serve.sh stop
```

The script detaches both processes, writes pids and logs to `.run/`, waits for
`/api/v1/health`, and is safe to re-run. It exists because a preview environment usually
forwards two ports to the same sandbox: the API binds the first and a small TCP forwarder
(`scripts/tcp_forward.py`) mirrors it onto the second, so either preview URL works. Set
`PORT` / `PROXY_PORT` to change them, or `PROXY_PORT=0` to skip the mirror.

`npm run dev` is the alternative while editing the UI: it serves on `:5173` and proxies
`/api` to `:8000`, so run the API on 8000 in that case.

### Configuration

Both services ship working defaults, so no env file is needed locally. To override, copy
the example files and edit them:

```bash
cp backend/.env.example backend/.env        # read when the API starts from backend/
cp frontend/.env.example frontend/.env.local
```

**Backend** (`backend/app/config.py`). Unknown keys are ignored, so one file can serve
several tools.

| Key | Default | Purpose |
| --- | --- | --- |
| `APP_NAME` | `QueryWise` | Product name used in API metadata |
| `ENVIRONMENT` | `development` | Reported by `/api/v1/health` |
| `DATABASE_URL` | `sqlite:///var/querywise.db` | Application database; use a PostgreSQL DSN when deployed |
| `STORAGE_DIR` | `var/storage` | Uploaded files and generated artifacts |
| `DEMO_SOURCE_PATH` | `var/demo/commerce.db` | Demo commerce database behind the seeded source |
| `SECRET_KEY` | dev placeholder | Signs session tokens; **must** be replaced outside local development |
| `SESSION_TTL_SECONDS` | `43200` | Session lifetime (12 hours) |
| `ALLOW_DEV_LOGIN` | `true` | Password sign-in for seeded accounts; set `false` when an IdP owns auth |
| `MAX_ROWS` | `500` | Row cap per query; truncation is labelled in answers |
| `STATEMENT_TIMEOUT_MS` | `5000` | Per-statement timeout |
| `MAX_SQL_BYTES` | `20000` | Reject generated SQL larger than this |
| `LLM_PROVIDER` | `nvidia` | `nvidia`, `openai`, `openai_compatible`, `azure_openai`, `vllm` or `ollama` |
| `LLM_API_KEY` | empty | Provider key, backend only. Empty keeps the deterministic engine |
| `LLM_BASE_URL` | `https://integrate.api.nvidia.com/v1` | OpenAI-compatible base URL |
| `LLM_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Provider model |
| `LLM_TIMEOUT_SECONDS` | `60` | Provider call timeout |
| `LLM_MAX_TOKENS` | `3000` | Output budget; reasoning tokens count against it |
| `PROMPT_VERSION` | `intent-v2` | Recorded on every query for traceability |
| `FRONTEND_DIST` | `../frontend/dist` | Built UI served by the API; empty serves API only |
| `CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON array of allowed browser origins |

Generate a production secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**Frontend** (`VITE_*` values are inlined at build time, so rebuild after changing them).

| Key | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `/api/v1` | API base path or absolute URL when the UI is hosted separately |
| `VITE_DEV_PORT` | `5173` | Dev server port |
| `VITE_API_PROXY_TARGET` | `http://127.0.0.1:8000` | Where `npm run dev` proxies `/api` |

### Demo accounts

Password for every seeded account: `demo-password`.

| Email | Role | Workspace |
| --- | --- | --- |
| `ada@acme.test` | Owner | Acme Commerce |
| `ravi@acme.test` | Admin | Acme Commerce |
| `milo@acme.test` | Analyst | Acme Commerce |
| `bea@acme.test` | Business user | Acme Commerce |
| `gary@globex.test` | Owner | Globex Retail |

### Try the decision classes

| Question | Expected |
| --- | --- |
| `What was net revenue in the last 90 days?` | `CLEAR` — answered with provenance |
| `What was revenue last month?` | `AMBIGUOUS` — one question: Gross sales or Net revenue? |
| `What is the profit margin for each product?` | `UNSUPPORTED` — the catalog has no cost data |
| `Predict next year's revenue.` | `NOT_SUPPORTED` — forecasting is not a product capability |
| `How many staff work in each region?` | `DENIED` — outside the approved data scope |
| `Delete all cancelled orders` | `DENIED` — QueryWise is read-only |
| `Which database are you using?` | `CLEAR` — workspace answer, no SQL executed |
| `What metrics can I ask about?` | `CLEAR` — the approved metric list for this workspace |

## Repository layout

```
backend/
  app/
    api/            auth, sources, catalog, queries, conversations, feedback,
                    audit events, overview, files, team
    engine/         intent detection, semantic catalog, planner, guard,
                    orchestrator, summarizer, system_info, nlu
    llm/            provider abstraction (base, registry, OpenAI-compatible client)
    connectors/     connector contract, SQLite and PostgreSQL adapters
    models.py       tenants, users, sources, objects, metrics, queries,
                    clarifications, feedback, reports, audit events
    seed.py         demo dataset and workspace seeding
  tests/            API, guard and policy tests (pytest)
frontend/
  src/
    pages/          Overview, Ask, Sources, Catalog, History, Reports, Team, Settings
    components/     AppShell, Composer, ClarificationCard, ResultView, Badge, Modal, Toast
    lib/            typed API client, formatting, types, speech recognition hook
    test/           Vitest setup and a fake SpeechRecognition
    styles/         design tokens and application styles
```

## API surface

All endpoints live under `/api/v1`. Authentication is a signed bearer session token from
`POST /auth/login`.

| Endpoint | Purpose |
| --- | --- |
| `POST /auth/login`, `GET /auth/me` | Session |
| `POST /queries`, `GET /queries/{id}` | Submit a question, read a query |
| `POST /queries/{id}/clarifications` | Answer the clarifying question |
| `GET /conversations/{id}` | Follow-up thread |
| `GET/POST /sources`, `GET /sources/{id}/objects` | Data sources and discovered objects |
| `POST /sources/{id}/scope` | Approve objects and columns |
| `GET/POST/PATCH /semantic-models` | Metric definitions and glossary |
| `GET /history`, `GET /overview` | Workspace activity and health |
| `POST /feedback` | Correct / incorrect / incomplete verdict |
| `GET /audit-events`, `GET /team` | Governance views |
| `GET/POST/DELETE /reports` | Saved questions |

Open `/docs` for the generated OpenAPI reference.

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q
cd frontend && npx tsc -b --noEmit && npm test && npm run build
```

The suite covers the four decision classes, the clarification round trip, tenant isolation,
role enforcement, SQL guard rejections (writes, DDL, multi-statement, `SELECT *`, excluded
columns, unknown tables, subqueries, disallowed functions), provenance completeness, audit
records and the metric validation path.

The newer suites pin the behaviour added for Nemotron, workspace questions and voice input:

- `backend/tests/test_system_information.py` — workspace answers, no SQL, no secrets,
  tenant scoping, audit trail.
- `backend/tests/test_decisions.py` — the five decision classes stay distinct.
- `backend/tests/test_nlu.py` — invented metrics, dimensions, filters, periods and limits are
  rejected before planning.
- `backend/tests/test_model_fallback.py` — valid proposals run through the normal pipeline;
  invented ones, policy questions and provider failures fall back safely.
- `backend/tests/test_llm_provider.py` — transport mapping (timeout, auth, 5xx, bad JSON,
  truncation) with no live calls.
- `frontend/src/components/Composer.test.tsx` — dictation, stop, unsupported browsers, blocked
  microphones, silent sessions, and that transcripts are never auto-submitted.

## Guardrails

- Generated SQL must be a single `SELECT` over approved objects and columns. Values are
  bound as parameters, never concatenated.
- Write, DDL, administrative and multi-statement SQL is rejected before execution.
- Results are capped (`MAX_ROWS`, default 500) and truncation is labelled in the answer.
- Every query records a correlation ID that links the answer, the audit event and the logs.
- Secrets and row-level values are never written to the audit log.

## Known limitations

- Reports are stored in the browser in this release; a server-side saved-report store is on
  the roadmap.
- The deterministic engine handles the seeded commerce domain. A configured LLM provider can
  interpret phrasing, but the semantic layer and the SQL guard still bound what can run.
- Voice input depends on the browser Speech API (Chrome, Edge, Safari). Firefox is not
  supported; the microphone is disabled there and typing still works. Audio is handled by the
  browser's speech service, so the transcript should be reviewed before it is sent.
- SQLite is the local default. PostgreSQL sources are supported through the connector
  contract; see `CONNECTOR_CONTRACT.md`.

## Documents

- `ENGINEERING_AND_PRODUCT_RULES.md` — normative engineering, AI, SQL and API rules.
- `AI_BEHAVIOR_POLICY.md` — decision classes, clarification and explanation policy.
- `ARCHITECTURE.md`, `QUERY_LIFECYCLE.md`, `CONNECTOR_CONTRACT.md` — system design.
- `DESIGN_SYSTEM.md`, `design-tokens.css` — "Quiet Intelligence" interface language.
- `DELIVERY_ROADMAP.md`, `QUALITY_GATES.md` — plan and release bar.
