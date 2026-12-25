# AGENTS.md

Repository memory for QueryWise. Read this before changing code.

## Layout

- `backend/app/api/` — FastAPI routers, one module per resource. Register new routers in
  `app/main.py` (`routers = (...)` tuple).
- `backend/app/engine/` — the governed query pipeline: `intent.py` (decision classes),
  `catalog.py` (semantic layer), `planner.py` (SQL build), `guard.py` (SQL validation),
  `orchestrator.py` (end-to-end flow), `summarize.py` (answer text, limitations).
- `backend/app/connectors/` — connector contract plus SQLite and PostgreSQL adapters.
- `frontend/src/pages/` — one file per route; `App.tsx` holds the router.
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
cd frontend && npx tsc --noEmit && npm run build
```

`.run/` holds pids and logs and is git-ignored. The preview forwards both 12000 and 12001,
which is why `scripts/serve.sh` starts a TCP mirror; a bare uvicorn on one port leaves the
other preview URL returning 502.

The API serves `frontend/dist` when it exists, so a rebuild is enough to refresh the
single-origin preview. Runtime data lives in `backend/var/` and is git-ignored; delete
`backend/var/querywise.db` to reseed from scratch.

## Conventions

- Decision classes are exactly `CLEAR`, `AMBIGUOUS`, `UNSUPPORTED`, `DENIED`
  (`AI_BEHAVIOR_POLICY.md`). Never add a fifth.
- Every answer must carry provenance: metric + version, source, freshness, filters, row
  count, validation checks, correlation ID, assumptions, limitations.
- The engine is deterministic and catalog-grounded. Do not answer from model knowledge.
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
- `limitations_for()` must not copy assumptions into limitations; the evidence panel renders
  both lists and duplicates look like a bug.
- Month and quarter shifts use `_shift_months()` so period boundaries stay calendar-correct.

## Tests

`backend/tests` covers decision classes, clarification round trip, tenant isolation, role
enforcement, SQL guard rejections, provenance completeness and audit records. Add a test
with every behaviour change; the suite must stay green before a commit.
