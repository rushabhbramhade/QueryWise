# QueryWise Query Lifecycle and State Model

## Query states

`RECEIVED` → `AUTHORIZED` → `CONTEXT_RETRIEVED` → `INTENT_READY` → one of:

- `CLARIFICATION_REQUIRED` → `CLARIFICATION_RECEIVED` → `INTENT_READY`
- `UNSUPPORTED` (terminal)
- `DENIED` (terminal)

Then:

`PLAN_READY` → `SQL_CANDIDATE` → `VALIDATING` → one of:

- `REJECTED` (terminal, safe reason recorded)
- `READY_TO_EXECUTE` → `RUNNING` → one of:
  - `SUCCEEDED`
  - `PARTIAL` (only if explicitly safe and labeled)
  - `FAILED`
  - `TIMED_OUT`
  - `CANCELLED`

After successful execution:

`RESULT_VALIDATED` → `ANSWER_READY` → `DELIVERED`.

## Structured intent contract (illustrative)

```json
{
  "intent": "rank_customers",
  "sources": ["source_123"],
  "metric_id": "metric.net_revenue",
  "dimensions": ["customer"],
  "filters": [],
  "time_range": {
    "kind": "relative",
    "value": 90,
    "unit": "day"
  },
  "sort": [{"field": "metric.net_revenue", "direction": "desc"}],
  "limit": 10,
  "clarification_status": "resolved",
  "assumptions": [],
  "unsupported_parts": []
}
```

The schema must be versioned, validated and grounded in the authorized catalog. Free-form SQL is not an intent contract.

## Clarification policy

Ask a question only when a missing or ambiguous element can materially change the result. Prefer a single, focused question with 2–5 understandable options and an optional “Something else” path. Examples include competing business metrics, unclear entity scope, missing date period when required, or an ambiguous status filter.

Do not ask when a term has one approved business definition and the request supplies enough context. If there are multiple reasonable interpretations but a safe default is explicitly configured by the organization, disclose the default and let the user change it. Keep the answer to a prior clarification in structured conversation context, and re-check authorization and freshness on follow-up questions.

## Result contract

A successful result should include:

- columns and types
- rows or a paginated result reference
- row count and truncation status
- source IDs and connection mode
- semantic metric IDs and definition versions
- applied filters and time range
- execution time and duration
- freshness/sync watermark
- validation status and limitations
- safe SQL/evidence view when policy allows

A result explanation may summarize the returned data but must not invent causal claims or values not present in the verified result.
