# AGENTS.md

Repository memory for QueryWise. Read this before changing code.

## Layout

- `backend/app/api/` — FastAPI routers, one module per resource. Register new routers in
  `app/main.py` (`routers = (...)` tuple).
- `backend/app/engine/` — the governed query pipeline: `intent.py` (decision classes),
  `catalog.py` (semantic layer), `planner.py` (SQL build), `guard.py` (SQL validation),
  `orchestrator.py` (end-to-end flow), `summarize.py` (answer text, limitations),
  `nlu.py` (model proposal + catalog validation), `system_info.py` (workspace answers).
- `backend/app/llm/` — provider abstraction: `base.py` (errors, `Completion`),
  `registry.py` (`build_provider`, `describe_configuration`), `openai_compatible.py`
  (the only place `httpx` talks to a provider).
- `backend/app/connectors/` — connector contract plus SQLite and PostgreSQL adapters.
- `backend/app/engine/actions.py` — the governed write engine (preview, confirm, cancel,
  undo, verification). `backend/app/api/actions.py` exposes it.
- `backend/app/api/data.py` — read-only data browser: `GET /api/v1/data/objects` lists approved
  tables with column metadata and the write operations the caller may use, and
  `GET /api/v1/data/objects/{name}/rows` pages rows through the connector and the SQL guard.
  Writes never go through here; the UI sends every change to `/api/v1/actions/previews`.
- `backend/app/capabilities.py` — startup reconciliation of stored source capabilities;
  rebuilds the demo sandbox when `demo_data.py`'s `DEMO_DATA_VERSION` moves.
- `frontend/src/pages/` — one file per route; `App.tsx` holds the router. `Data.tsx`
  (`/data`) browses table rows and opens the governed create/update/delete preview flow.
- `frontend/src/lib/speech.ts` — `useSpeechRecognition`, the voice-input state machine.
- `frontend/src/styles/app.css` — all application CSS. Design tokens come from the root
  `design-tokens.css` and `DESIGN_SYSTEM.md`.

## Commands

```bash
# everything (API + built UI on :12000, mirrored on :12001)
./scripts/serve.sh start|stop|status|logs

# backend alone
cd backend && .venv/bin/uvicorn app.main:app --port 8000
cd backend && .venv/bin/python -m pytest -q
cd backend && .venv/bin/ruff check app tests

# frontend
cd frontend && npm run dev
cd frontend && npx tsc -b --noEmit && npm test && npm run build
```

`.run/` holds pids and logs and is git-ignored. The preview forwards both 12000 and 12001,
which is why `scripts/serve.sh` starts a TCP mirror; a bare uvicorn on one port leaves the
other preview URL returning 502.

The API serves `frontend/dist` when it exists, so a rebuild is enough to refresh the
single-origin preview. Runtime data lives in `backend/var/` and is git-ignored; delete
`backend/var/querywise.db` to reseed from scratch.

## Conventions

- Decision classes are exactly `CLEAR`, `AMBIGUOUS`, `UNSUPPORTED`, `NOT_SUPPORTED`,
  `DENIED` (`AI_BEHAVIOR_POLICY.md`). `UNSUPPORTED` is a catalog gap; `NOT_SUPPORTED` is a
  missing product capability. Keep them apart in the API, the badges and the copy, and never
  add a sixth.
- Every answer must carry provenance: metric + version, source, freshness, filters, row
  count, validation checks, correlation ID, assumptions, limitations.
- The engine is deterministic and catalog-grounded. Do not answer from model knowledge.
- Writes are always two-step: a preview row (`ActionRequest`) is created, then confirmed with
  a token issued by `GET /actions/{id}/token` at the moment of confirmation. Tokens are
  stored hashed, are single use, and previews expire. Deletes additionally require the typed
  phrase in `confirm_text`; a missing or wrong phrase is `CONFIRMATION_REQUIRED`.
- A change request may name its record by value instead of by key: "the customer Nadia
  Fischer" or "Nadia Fischer's segment". `explore_intent._lookup_from_text` reads the value,
  `actions.resolve_key` turns it into a primary key through the read guard, and a lookup that
  matches nothing (`RECORD_NOT_FOUND`) or several rows (`RECORD_AMBIGUOUS`) never guesses —
  it answers with the candidate keys and the user picks one. `_table_from_field_cues` infers
  the table only when the named fields belong to exactly one approved table.
- A change with no record at all ("delete all cancelled orders") stays `DENIED` with the
  one-record-at-a-time message; it is not a clarification.
- Structure changes are a different refusal, never the bulk-change one: `detect_structure_change`
  catches DDL words ("drop the customers table"), "add a column", and a rename whose target is an
  approved object rather than a record ("rename the customers to store_customer"). A record cue
  (`named …`, `id`, or a table-plus-number) means it is a record rename, so "rename customer 12 to
  Acme Ltd" still previews.
- Free-text clarification answers keep the original question: `_clarified_question` appends
  the answer as `field=value`, so "Add a product named Widget priced at 9.99" plus "category
  is hardware" still becomes one create preview.
- An update that changes nothing is refused at preview time (`NOTHING_TO_UPDATE`) rather
  than at confirm, so a preview never promises a write it cannot perform.
- `ActionConfirmIn` forbids unknown fields, so a misspelled payload fails with 422 instead of
  silently confirming without the phrase.
- A language model may only propose an intent: `nlu.validate_proposal` drops any metric,
  dimension, filter value, period or limit the catalog does not contain. The model never
  sees rows, never writes SQL, and a rejected proposal degrades to `UNSUPPORTED`. Policy
  checks run before any provider call.
- Generated SQL is parsed with `sqlglot` and validated against approved objects and
  columns before execution. Only single `SELECT` statements run.
- API responses are typed in `frontend/src/lib/types.ts`; update the type when the
  serializer changes.
- Comments should explain non-obvious intent only; the docs above carry the rationale.

## Configuration

- Backend settings live in `backend/app/config.py` (pydantic-settings). Env keys are the
  field names upper-cased; `.env` is read from the process working directory, so run uvicorn
  from `backend/`. `backend/.env.example` documents every key and a test asserts it stays in
  sync with `Settings.model_fields`.
- Frontend keys are `VITE_*` only (`frontend/.env.example`): API base URL, dev port and dev
  proxy target. They are inlined at build time.
- Empty values for `LLM_API_KEY` and `FRONTEND_DIST` normalize to `None`; `FRONTEND_DIST`
  unset means the API serves no UI.

## Gotchas

- Seeding runs inside FastAPI startup. Use the `_run_async()` helper in `app/seed.py` rather
  than `asyncio.run()` when an event loop may already be running.
- CSS grids in the Ask layout use `grid-template-columns: minmax(0, 1fr)`. Removing it lets
  long SQL or JSON widen the card past the viewport.
- History shows a decision badge plus a state badge only when the labels differ; use
  `decisionLabel()` / `stateLabel()` from `components/Badge.tsx` for comparisons.
- A query that produced a write stays at `ACTION_REQUIRED` forever. Show the outcome from
  `action_status` / `action_undone` on the history summary instead of the query state.
- `ActionPreviewCard` is controlled: `ResultView` owns the action state and passes `action`
  plus `onChange`, so the header chip updates when a change is confirmed or undone.
- `limitations_for()` must not copy assumptions into limitations; the evidence panel renders
  both lists and duplicates look like a bug.
- Month and quarter shifts use `_shift_months()` so period boundaries stay calendar-correct.
- Model proposals are cached in-process for 10 minutes keyed by a hash of the catalog
  contract, so an identical repeated question costs no second provider call. Tests clear it
  through an autouse fixture in `tests/conftest.py`; keep that fixture when adding tests that
  count provider calls.
- Workspace answers (`system_info.py`) must never include a DSN, host, path, credential or
  another tenant's metadata. They answer from configuration and never touch the source.
- Provider error bodies are redacted (`OpenAICompatibleProvider._redact`) before they reach a
  log; do not log a raw provider response or the API key.
- The composer treats a voice transcript as text: it is inserted for review and never
  auto-submitted. Firefox has no Speech API, so the mic must stay disabled there.

## Tests

`backend/tests` covers decision classes, clarification round trip, tenant isolation, role
enforcement, SQL guard rejections, provenance completeness and audit records.
`test_actions.py` drives real writes against the tenant sandbox: preview, phrase gate,
single-use tokens, expiry, permissions, concurrency rejection, verification, undo and the
history outcome. `test_source_metadata.py` pins capability reconciliation and schema refresh. The newer files
pin the interpretation layer and workspace answers: `test_llm_provider.py` (transport mapping
without live calls), `test_nlu.py` (untrusted proposals), `test_model_fallback.py` (the model
cannot bypass governance and provider failures degrade), `test_system_information.py`
(workspace answers run no SQL), `test_decisions.py` (the five classes stay distinct).

`frontend` uses Vitest with jsdom: `Composer.test.tsx` drives a fake `SpeechRecognition`
from `src/test/fakeRecognition.ts`, `ResultView.test.tsx` covers the answer variants,
`ActionPreviewCard.test.tsx` covers preview, typed phrase, undo and failure reasons.

Add a test with every behaviour change; the suite must stay green before a commit.
