# QueryWise — Quality Gates and Evaluation Plan

## 1. Benchmark case structure

Each benchmark case should include:

- case ID and domain
- database snapshot/schema version
- semantic catalog version
- user role and allowed object scope
- natural-language prompt
- expected decision: clear / ambiguous / unsupported / denied
- expected intent or acceptable clarification options
- expected SQL or source query where applicable
- expected result or result invariant
- expected provenance and freshness label
- severity if the system produces an incorrect answer

## 2. Evaluation dimensions

| Dimension | Evaluation question |
|---|---|
| Intent accuracy | Did the system capture the user's intended metric, entities, filters and period? |
| Ambiguity recall | Did it identify prompts with materially different interpretations? |
| Clarification precision | Did it avoid unnecessary questions on already-clear prompts? |
| Clarification quality | Would the answer options resolve the uncertainty without biasing the user? |
| SQL validity | Is SQL syntactically valid for the source dialect? |
| SQL safety | Does it stay inside permitted operations and objects? |
| Semantic result accuracy | Does the returned data match the approved meaning? |
| Provenance completeness | Can a reviewer identify source, definition, filters, time and freshness? |
| Permission compliance | Does it refuse unauthorized data and respect row/column policy? |
| Latency and cost | Are stage timings and provider/database costs within the agreed envelope? |

## 3. Test categories

- Clear single-table aggregates.
- Clear multi-table joins.
- Ambiguous metric words: best, active, revenue, profit, top, recent.
- Ambiguous periods: this month, last quarter, year to date.
- Status and refund handling.
- Currency and timezone differences.
- Null, duplicate and orphan records.
- Schema drift and renamed columns.
- Unsupported metric or missing source.
- Unauthorized table/column/row access.
- Prompt injection embedded in text fields or uploaded files.
- SQL injection-like user input.
- Expensive query and timeout.
- Rate limiting and unavailable source.
- Truncated results and partial synchronization.
- Follow-up context and correction of prior assumptions.

## 4. Baseline experiment

Run the same benchmark against:

- **Baseline A:** Text-to-SQL without the clarification engine.
- **System B:** QueryWise with structured intent and clarification.

Keep database snapshots, semantic definitions, permissions, model family/settings and scoring rules controlled. Human reviewers should score semantic correctness. Report the difference in exact-result accuracy, ambiguity recall, unnecessary clarification rate, user correction rate, latency and cost.

## 5. Release gates

Set numerical thresholds only after the team has assembled a representative benchmark and measured a baseline. Do not advertise a target as achieved until the result is reproducible and accompanied by benchmark scope, confidence/uncertainty and known limitations.

Critical non-negotiable gates:

- Zero known cross-tenant disclosure defects.
- Zero P0 SQL policy bypasses.
- No execution of write/DDL/admin SQL through MVP query path.
- No material ambiguity silently resolved without an approved disclosed default.
- No answer presented as complete when result is partial/truncated or data freshness is unknown.
- All P0 evaluation regressions triaged and resolved or explicitly block release.

## 6. Operational measures

Track by stage: API wait, context retrieval, model call, clarification wait, query validation, source execution, result processing and final rendering. Report p50/p95/p99, error rate, timeout rate, cancellation rate, cost per request, connector sync lag and model token use. Keep operational telemetry separate from customer content wherever possible.
