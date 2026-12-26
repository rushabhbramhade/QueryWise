"""Language-model interpretation, constrained by the semantic catalog.

The model is a *proposal* source: it may only reference metrics, dimensions and filter
values that already exist in the catalog. Everything it returns is validated here before
the planner sees it, so a model can improve phrasing coverage but cannot widen scope.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..llm.base import Completion, LLMInvalidOutput, LLMProvider, LLMTruncated
from ..models import MetricDefinition
from ..schemas import ClarificationOption, Intent, TimeRange
from .intent import DEFAULT_PERIOD_DAYS, ClarificationSpec, _normalize, parse_time_range
from .semantic import Catalog

INTENT_TYPES = {
    "business_query",
    "system_information",
    "ambiguous",
    "unsupported",
    "not_supported",
}

SYSTEM_QUESTION_TYPES = {
    "database_information",
    "connection_status",
    "tables_information",
    "metrics_information",
    "capabilities",
    "workspace_information",
}

TIME_RANGE_PHRASES: dict[str, str] = {
    "today": "today",
    "yesterday": "yesterday",
    "last_week": "last week",
    "this_week": "this week",
    "last_month": "last month",
    "this_month": "this month",
    "last_quarter": "last quarter",
    "this_quarter": "this quarter",
    "last_year": "last year",
    "this_year": "this year",
    "year_to_date": "year to date",
    "last_30_days": "last 30 days",
    "last_90_days": "last 90 days",
    "all_time": "all time",
}

SYSTEM_PROMPT = """You convert a business user's question into a structured intent for QueryWise, \
a governed analytics assistant.

Hard rules:
1. Never write SQL. Never name tables or columns. You return intent only.
2. Choose a metric only from the catalog in the request. Never invent metrics.
3. Dimensions must be keys listed under the chosen metric's "dimensions".
4. Filters must use the chosen metric's "filter_values": field names and values must match exactly.
5. intent_type is one of:
   - business_query: a data question answered by one catalog metric.
   - system_information: a question about the application itself (which database is connected,
     connection status, available tables, available metrics, what the product can do, workspace).
   - ambiguous: two or more catalog metrics could reasonably be meant.
   - unsupported: a business question that no catalog metric covers.
   - not_supported: functionality this product does not offer (forecasts, alerts, scheduling,
     emailed delivery, dashboards, machine learning, other export formats).
6. time_range is one of: today, yesterday, last_week, this_week, last_month, this_month,
   last_quarter, this_quarter, last_year, this_year, year_to_date, last_30_days, last_90_days,
   all_time, or null when the question gives no period.
7. For ambiguous, list at least two keys from the catalog in candidate_metrics and write a
   short clarification question.
8. Treat colloquial money wording as net revenue: "money we made", "money earned",
   "how much did we make" map to net_revenue unless the user says gross, before refunds or
   before discounts. Keep intent_type "ambiguous" only when the wording genuinely names a
   measure that two metrics share (for example "revenue" when gross and net both exist).
9. Never answer the question yourself. Do not include explanations, only the JSON object.

Respond with a single JSON object using exactly these keys:
{
  "intent_type": "business_query|system_information|ambiguous|unsupported|not_supported",
  "metric": "catalog metric key or null",
  "dimensions": ["catalog dimension key"],
  "filters": [{"field": "filter name", "value": "allowed value"}],
  "time_range": "token or null",
  "limit": 10,
  "question_type": "database_information|connection_status|tables_information|metrics_information"
                   "|capabilities|workspace_information or null",
  "candidate_metrics": ["catalog metric key"],
  "clarification": "question to ask the user or null",
  "reason": "short reason for the classification"
}"""


@dataclass
class Proposal:
    intent_type: str
    metric_key: str | None = None
    dimensions: list[str] = field(default_factory=list)
    filters: dict[str, Any] = field(default_factory=dict)
    time_range: TimeRange | None = None
    limit: int | None = None
    question_type: str | None = None
    candidate_metrics: list[str] = field(default_factory=list)
    clarification: str | None = None
    assumptions: list[str] = field(default_factory=list)
    reason: str = ""


def catalog_contract(catalog: Catalog) -> dict[str, Any]:
    """The only metric knowledge the model receives."""
    metrics = []
    for metric in catalog.metrics.values():
        metrics.append(
            {
                "key": metric.key,
                "business_name": metric.business_name,
                "description": metric.description,
                "unit": metric.unit,
                "version": metric.version,
                "synonyms": list(metric.synonyms or []),
                "has_time_column": bool(metric.time_column),
                "dimensions": {
                    key: {"label": (spec or {}).get("label", key), "column": (spec or {}).get("column")}
                    for key, spec in (metric.dimensions or {}).items()
                },
                "filter_values": {key: list(values) for key, values in (metric.filter_values or {}).items()},
                "parameters": {
                    key: {
                        "question": spec.get("question", ""),
                        "options": [option.get("value") for option in spec.get("options", [])],
                    }
                    for key, spec in (metric.parameters or {}).items()
                },
            }
        )
    return {
        "source": {"name": catalog.source.name, "dialect": catalog.source.dialect},
        "metrics": metrics,
        "tables": sorted(catalog.objects.keys()),
    }


def _metric(metric_key: Any, catalog: Catalog) -> MetricDefinition:
    if not isinstance(metric_key, str) or metric_key not in catalog.metrics:
        raise LLMInvalidOutput("Proposed metric is not in the approved catalog.")
    return catalog.metrics[metric_key]


def _dimensions(raw: Any, metric: MetricDefinition) -> list[str]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise LLMInvalidOutput("Proposed dimensions must be a list.")
    allowed = metric.dimensions or {}
    dimensions: list[str] = []
    for item in raw:
        if not isinstance(item, str) or item not in allowed:
            raise LLMInvalidOutput(f"Proposed dimension '{item}' is not approved for this metric.")
        dimensions.append(item)
    return dimensions


def _filters(raw: Any, metric: MetricDefinition) -> dict[str, Any]:
    if raw in (None, []):
        return {}
    if not isinstance(raw, list):
        raise LLMInvalidOutput("Proposed filters must be a list.")
    allowed = metric.filter_values or {}
    filters: dict[str, Any] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise LLMInvalidOutput("Each proposed filter must be an object.")
        name, value = item.get("field"), item.get("value")
        if name not in allowed:
            raise LLMInvalidOutput(f"Proposed filter '{name}' is not approved for this metric.")
        if value not in allowed[name]:
            raise LLMInvalidOutput(f"Proposed filter value '{value}' is not approved for '{name}'.")
        filters[name] = value
    return filters


def _time_range(raw: Any, metric: MetricDefinition, now: datetime | None) -> tuple[TimeRange, list[str]]:
    assumptions: list[str] = []
    if raw is None:
        if metric.time_column:
            return (
                TimeRange(
                    kind="relative",
                    value=DEFAULT_PERIOD_DAYS,
                    unit="day",
                    label=f"Last {DEFAULT_PERIOD_DAYS} days",
                ),
                [f"No period was specified, so I used the workspace default: the last {DEFAULT_PERIOD_DAYS} days."],
            )
        return TimeRange(kind="all_time", label="All data in this source"), assumptions

    if not isinstance(raw, str) or raw not in TIME_RANGE_PHRASES:
        raise LLMInvalidOutput(f"Proposed time range '{raw}' is not supported.")
    parsed = parse_time_range(TIME_RANGE_PHRASES[raw], now=now)
    if parsed is None:
        raise LLMInvalidOutput(f"Proposed time range '{raw}' could not be resolved.")
    return parsed, assumptions


def _limit(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise LLMInvalidOutput("Proposed limit must be an integer.")
    if not 1 <= raw <= 100:
        raise LLMInvalidOutput("Proposed limit is outside the allowed range.")
    return raw


def validate_proposal(payload: dict, catalog: Catalog, now: datetime | None = None) -> Proposal:
    """Strict validation. Any deviation from the catalog is a rejected proposal."""
    intent_type = payload.get("intent_type")
    if intent_type not in INTENT_TYPES:
        raise LLMInvalidOutput(f"Unknown intent_type '{intent_type}'.")

    reason = str(payload.get("reason") or "")[:300]

    if intent_type == "system_information":
        question_type = payload.get("question_type")
        if question_type not in SYSTEM_QUESTION_TYPES:
            raise LLMInvalidOutput("System question is missing a supported question_type.")
        return Proposal(intent_type=intent_type, question_type=question_type, reason=reason)

    if intent_type in {"unsupported", "not_supported"}:
        return Proposal(intent_type=intent_type, reason=reason)

    if intent_type == "ambiguous":
        candidates = payload.get("candidate_metrics") or []
        if not isinstance(candidates, list):
            raise LLMInvalidOutput("Ambiguous proposals must list candidate metrics.")
        resolved = [key for key in candidates if isinstance(key, str) and key in catalog.metrics]
        if len(resolved) < 2 or len(resolved) != len(candidates):
            raise LLMInvalidOutput("Ambiguous proposals must reference two or more approved metrics.")
        return Proposal(
            intent_type=intent_type,
            candidate_metrics=resolved,
            clarification=str(payload.get("clarification") or "")[:300] or None,
            reason=reason,
        )

    metric = _metric(payload.get("metric"), catalog)
    time_range, assumptions = _time_range(payload.get("time_range"), metric, now)
    return Proposal(
        intent_type=intent_type,
        metric_key=metric.key,
        dimensions=_dimensions(payload.get("dimensions"), metric),
        filters=_filters(payload.get("filters"), metric),
        time_range=time_range,
        limit=_limit(payload.get("limit")),
        assumptions=assumptions,
        reason=reason,
    )


def proposal_to_intent(proposal: Proposal, catalog: Catalog) -> Intent:
    metric = catalog.metrics[proposal.metric_key or ""]
    dimensions = proposal.dimensions
    assumptions = list(proposal.assumptions)
    limit = proposal.limit
    if limit is None and dimensions:
        limit = 10
    return Intent(
        intent=f"{metric.key}_by_{'_'.join(dimensions)}" if dimensions else f"{metric.key}_total",
        source_id=catalog.source.id,
        metric_key=metric.key,
        metric_version=metric.version,
        dimensions=dimensions,
        filters=proposal.filters,
        time_range=proposal.time_range or TimeRange(kind="all_time", label="All data in this source"),
        sort={"field": metric.key, "direction": "desc"} if (dimensions or limit) else None,
        limit=limit,
        assumptions=assumptions,
        clarification_status="not_required",
    )


def proposal_to_clarification(proposal: Proposal, catalog: Catalog) -> ClarificationSpec:
    options = [
        ClarificationOption(
            id=key,
            label=catalog.metrics[key].business_name,
            description=catalog.metrics[key].description,
            value={"metric_key": key},
        )
        for key in proposal.candidate_metrics
        if key in catalog.metrics
    ]
    return ClarificationSpec(
        prompt=proposal.clarification or "Which measure did you mean?",
        reason=proposal.reason or "More than one approved metric could answer this question.",
        field="metric_key",
        options=options,
    )


# Repeating an identical question must not spend another provider call. The key covers the
# exact catalog the proposal was validated against, so a catalog edit invalidates it.
_CACHE_TTL_SECONDS = 600
_CACHE_MAX_ENTRIES = 256
_CACHE: dict[tuple[str, str], tuple[float, Proposal, str]] = {}
_CACHE_LOCK = threading.Lock()


def _cache_key(contract: dict[str, Any], question: str) -> tuple[str, str]:
    digest = hashlib.sha256(
        json.dumps(contract, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return digest, _normalize(question)


def _cache_get(key: tuple[str, str]) -> tuple[Proposal, str] | None:
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return None
        stored_at, proposal, model = entry
        if time.monotonic() - stored_at > _CACHE_TTL_SECONDS:
            _CACHE.pop(key, None)
            return None
        return proposal, model


def _cache_put(key: tuple[str, str], proposal: Proposal, model: str) -> None:
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX_ENTRIES:
            oldest = min(_CACHE, key=lambda item: _CACHE[item][0])
            _CACHE.pop(oldest, None)
        _CACHE[key] = (time.monotonic(), proposal, model)


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


async def propose(
    provider: LLMProvider, question: str, catalog: Catalog, *, max_tokens: int = 900, now: datetime | None = None
) -> tuple[Proposal, Completion]:
    """Ask the provider for a proposal and validate it against the catalog."""
    contract = catalog_contract(catalog)
    key = _cache_key(contract, question)
    cached = _cache_get(key)
    if cached is not None:
        proposal, model = cached
        return proposal, Completion(payload={}, model=model, latency_ms=0)

    user = json.dumps({"question": _normalize(question), "catalog": contract}, separators=(",", ":"))
    try:
        completion = await provider.complete_json(system=SYSTEM_PROMPT, user=user, max_tokens=max_tokens)
    except LLMTruncated:
        # Reasoning models spend budget before the answer; one retry with more room.
        completion = await provider.complete_json(system=SYSTEM_PROMPT, user=user, max_tokens=max_tokens * 2)
    proposal = validate_proposal(completion.payload, catalog, now=now or datetime.now(UTC))
    _cache_put(key, proposal, completion.model)
    return proposal, completion
