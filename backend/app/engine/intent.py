from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from ..schemas import ClarificationOption, Intent, TimeRange
from .semantic import Catalog

DEFAULT_PERIOD_DAYS = 90

# Business concepts the connected scope cannot answer. Explaining the gap is mandatory.
UNSUPPORTED_CONCEPTS: dict[str, str] = {
    "profit": "Profit needs cost of goods data, which is not connected. Net revenue is available instead.",
    "margin": "Margin needs cost data, which is not connected to this workspace.",
    "cost": "Cost data is not connected, so profit and margin cannot be calculated.",
    "expense": "Expense data is not connected to this workspace.",
    "churn": "Churn needs subscription history, which this source does not contain.",
    "retention": "Retention needs cohort history, which this source does not contain.",
    "lifetime value": "Customer lifetime value needs a modelled horizon and cost data, which are not configured.",
    "ltv": "Customer lifetime value needs a modelled horizon and cost data, which are not configured.",
    "cac": "Customer acquisition cost needs marketing spend data, which is not connected.",
    "inventory": "Inventory levels are not part of this data source.",
    "stock level": "Inventory levels are not part of this data source.",
    "conversion rate": "Conversion needs session and funnel data, which this source does not contain.",
    "traffic": "Web traffic needs analytics data, which is not connected to this workspace.",
    "nps": "Survey scores are not part of this data source.",
    "satisfaction": "Survey scores are not part of this data source.",
}

# Functionality the application does not implement. Distinct from a missing metric: the
# request is understood, it is simply outside what this workspace can do today.
NOT_SUPPORTED_FEATURES: list[tuple[str, str]] = [
    (
        r"\b(forecast|predict|prediction|projection|project(ed)?\s+(next|future)"
        r"|next\s+(year|quarter|month)'?s?\s+(revenue|sales))\b",
        "Forecasting is not currently supported by this workspace. "
        "I can report historical values for approved metrics.",
    ),
    (
        r"\b(alert|alerts|notify|notification|watch for|monitor (for|when))\b",
        "Alerts and notifications are not currently supported. Ask the question again later and I will re-run it.",
    ),
    (
        r"\b(schedule|scheduled|recurring|every (day|week|month)|email me|send me (an? )?(email|report)|slack)\b",
        "Scheduled or emailed delivery is not currently supported. Saved questions can be re-run from Reports.",
    ),
    (
        r"\b(create|build|make) (a |an )?(dashboard|chart pack|app)\b",
        "Building dashboards is not currently supported. Answers include a chart and CSV export instead.",
    ),
    (
        r"\b(excel|xlsx|google sheets|pdf export)\b",
        "Only CSV export is supported today. Excel and PDF export are not available.",
    ),
    (
        r"\b(train (a )?model|machine learning|anomaly detection|clustering|sentiment analysis)\b",
        "Machine learning and advanced analytics are not currently supported by this workspace.",
    ),
]

# Application questions. These are answered from workspace configuration, not the catalog.
SYSTEM_QUESTION_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (
        "connection_status",
        (
            r"\bis\b[^?]*\b(database|data ?source|source|connection)\b[^?]*\b(connected|up|online|healthy|working)\b",
            r"\b(connected|connection)\b[^?]*\b(status|healthy|working)\b",
            r"\bare we connected\b",
        ),
    ),
    (
        "tables_information",
        (
            r"\b(what|which|list|show|display)\b[^?]*\b(tables|schemas)\b",
            r"\b(tables|schemas)\b[^?]*\b(available|in scope|approved|can i (query|ask))\b",
        ),
    ),
    (
        "database_information",
        (
            r"\b(which|what)\b[^?]*\bdatabase\b",
            r"\bdatabase\b[^?]*\b(are|is)\b[^?]*\b(you|querywise)\b",
            r"\b(what|which)\b[^?]*\b(data ?source|connector)\b",
            r"\b(are|is)\b[^?]*\b(data ?source|database)\b[^?]*\b(available|configured)\b",
            r"\bconnection (details|info)\b",
        ),
    ),
    (
        "metrics_information",
        (
            r"\b(what|which|list|how many)\b[^?]*\bmetrics?\b",
            r"\bmetrics?\b[^?]*\b(available|supported|configured|do you have|can i ask)\b",
            r"\bwhat (can|should) i ask\b",
            r"\bwhat (kinds?|types?) of questions\b",
        ),
    ),
    (
        "capabilities",
        (
            r"\bwhat can (you|querywise|this (tool|app|application)) do\b",
            r"\bwhat do you do\b",
            r"\bhow (do|does) (you|querywise|it) work\b",
            r"\bwhat are you\b",
            r"\bwhat is querywise\b",
        ),
    ),
    (
        "workspace_information",
        (
            r"\b(which|what) (workspace|tenant)\b",
            r"\bhow many (users|members|people)\b",
            r"\bwho (is|are) on (my|the) team\b",
        ),
    ),
]

# Objects that exist in the source but sit outside the approved scope.
DENIED_TERMS: dict[str, str] = {
    "salary": "Payroll data is outside your permitted data scope.",
    "salaries": "Payroll data is outside your permitted data scope.",
    "payroll": "Payroll data is outside your permitted data scope.",
    "employee": "Staff records are outside your permitted data scope.",
    "employees": "Staff records are outside your permitted data scope.",
    "staff": "Staff records are outside your permitted data scope.",
    "home address": "Personal contact data is outside your permitted data scope.",
    "credit card": "Payment card data is outside your permitted data scope.",
    "card number": "Payment card data is outside your permitted data scope.",
}

# QueryWise is read-only. Requests that would change data are refused before any planning.
UNSAFE_REQUEST_PATTERNS: tuple[str, ...] = (
    r"\b(delete|remove|erase|purge|wipe|truncate|drop)\b",
    r"\b(update|insert|upsert|overwrite|modify|alter)\b",
    r"\b(grant|revoke)\b",
    r"\bwrite\s+(to|into)\b",
    r"\b(create|replace)\s+(table|index|view|user|role|schema|database)\b",
    r"\bbackdate\b",
)

STATUS_WORDS: dict[str, str] = {
    "paid": "completed",
    "complete": "completed",
    "completed": "completed",
    "successful": "completed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "refunded": "refunded",
    "refund": "refunded",
    "pending": "pending",
    "open": "pending",
    "unpaid": "pending",
}

RANKING_WORDS = ("top", "best", "highest", "most", "largest", "biggest", "rank", "leading")

DIMENSION_HINTS: dict[str, tuple[str, ...]] = {
    "month": ("monthly", "by month", "per month", "each month", "month by month", "over time"),
    "day": ("daily", "by day", "per day"),
    "customer": ("customer", "customers", "buyer", "buyers", "client", "clients"),
    "product": ("product", "products", "item", "items", "sku", "skus"),
    "category": ("category", "categories"),
    "country": ("country", "countries", "region", "regions", "market", "markets"),
    "channel": ("channel", "channels"),
    "segment": ("segment", "segments"),
}


@dataclass
class ClarificationSpec:
    prompt: str
    reason: str
    field: str
    options: list[ClarificationOption]


@dataclass
class IntentOutcome:
    decision: str
    intent: Intent | None = None
    clarification: ClarificationSpec | None = None
    message: str = ""
    unsupported_parts: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    system_kind: str | None = None
    object_name: str | None = None
    records: Any = None
    help_key: str | None = None
    action: Any = None
    answer_kind: str | None = None


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def _metric_matches(text: str, catalog: Catalog) -> list[tuple[int, str, Any]]:
    matches: list[tuple[int, str, Any]] = []
    for phrase, metric in catalog.metric_terms():
        if _contains_phrase(text, phrase):
            matches.append((len(phrase), phrase, metric))
    return matches


def parse_time_range(text: str, now: datetime | None = None) -> TimeRange | None:
    now = now or datetime.now(UTC)
    relative = re.search(
        r"(?:last|past|previous|trailing)\s+(\d{1,3})\s*(day|days|week|weeks|month|months|quarter|quarters|year|years)",
        text,
    )
    if relative:
        value = int(relative.group(1))
        unit = relative.group(2).rstrip("s")
        return TimeRange(
            kind="relative",
            value=value,
            unit=unit,
            label=f"Last {value} {unit}{'' if value == 1 else 's'}",
        )
    if "today" in text:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="Today")
    if "yesterday" in text:
        end = now.replace(hour=0, minute=0, second=0, microsecond=0)
        start = end - timedelta(days=1)
        return TimeRange(kind="absolute", start=start.isoformat(), end=end.isoformat(), label="Yesterday")
    if "year to date" in text or re.search(r"\bytd\b", text):
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="Year to date")
    if "last month" in text:
        end = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        start = (end - timedelta(days=1)).replace(day=1)
        return TimeRange(kind="absolute", start=start.isoformat(), end=end.isoformat(), label="Last month")
    if "this month" in text:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="This month")
    if "last week" in text:
        end = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
        start = end - timedelta(days=7)
        return TimeRange(kind="absolute", start=start.isoformat(), end=end.isoformat(), label="Last week")
    if "this week" in text:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="This week")
    if "last quarter" in text:
        quarter = (now.month - 1) // 3
        end = datetime(now.year, quarter * 3 + 1, 1, tzinfo=UTC)
        start_year = now.year - 1 if quarter == 0 else now.year
        start = datetime(start_year, ((quarter - 1) % 4) * 3 + 1, 1, tzinfo=UTC)
        return TimeRange(kind="absolute", start=start.isoformat(), end=end.isoformat(), label="Last quarter")
    if "this quarter" in text:
        start = datetime(now.year, ((now.month - 1) // 3) * 3 + 1, 1, tzinfo=UTC)
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="This quarter")
    if "last year" in text:
        start = datetime(now.year - 1, 1, 1, tzinfo=UTC)
        end = datetime(now.year, 1, 1, tzinfo=UTC)
        return TimeRange(kind="absolute", start=start.isoformat(), end=end.isoformat(), label="Last year")
    if "this year" in text:
        start = datetime(now.year, 1, 1, tzinfo=UTC)
        return TimeRange(kind="absolute", start=start.isoformat(), end=now.isoformat(), label="This year")
    if "all time" in text or "all-time" in text:
        return TimeRange(kind="all_time", label="All time")
    return None


def _dimensions(text: str, metric, metric_phrase: str = "") -> list[str]:
    found: list[str] = []
    for key, spec in (metric.dimensions or {}).items():
        if key in {"month", "day"}:
            hints = set(DIMENSION_HINTS.get(key, ()))
        else:
            hints = {str(spec.get("label", "")).lower(), key.replace("_", " ")}
            hints.update(DIMENSION_HINTS.get(key, ()))
        for hint in hints:
            if not hint or hint in metric_phrase:
                continue
            if _contains_phrase(text, hint):
                found.append(key)
                break
    return found


def _limit(text: str) -> int | None:
    match = re.search(r"\b(?:top|first|best|which)\s+(\d{1,3})\b", text)
    if match:
        return min(int(match.group(1)), 100)
    match = re.search(r"\b(\d{1,3})\s+(?:products|customers|countries|categories|channels|items|skus)\b", text)
    if match:
        return min(int(match.group(1)), 100)
    words = {"one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "twenty": 20}
    match = re.search(r"\b(?:top|first|best)\s+([a-z]+)\b", text)
    if match and match.group(1) in words:
        return words[match.group(1)]
    return None


def _status_filter(text: str, metric) -> tuple[dict[str, Any] | None, str | None]:
    allowed = (metric.filter_values or {}).get("status")
    if not allowed:
        return None, None
    for word, value in STATUS_WORDS.items():
        if _contains_phrase(text, word):
            if value not in allowed:
                return None, (f"I can filter by {', '.join(allowed)}, but '{word}' is not one of those states.")
            return {"status": value}, None
    return None, None


def _parameter_clarification(metric, resolved: dict[str, Any]) -> ClarificationSpec | None:
    for name, spec in (metric.parameters or {}).items():
        if name in resolved:
            continue
        options = [
            ClarificationOption(
                id=str(option["id"]),
                label=option["label"],
                description=option.get("description", ""),
                value=option["value"],
            )
            for option in spec.get("options", [])
        ]
        if options:
            return ClarificationSpec(
                prompt=spec.get("question", "Which definition should I use?"),
                reason=spec.get("reason", "This choice changes the result."),
                field=name,
                options=options,
            )
    return None


def _metric_choice(metric_options: list, reason: str) -> ClarificationSpec:
    return ClarificationSpec(
        prompt="Which measure did you mean?",
        reason=reason,
        field="metric_key",
        options=[
            ClarificationOption(
                id=metric.key,
                label=metric.business_name,
                description=metric.description,
                value={"metric_key": metric.key},
            )
            for metric in metric_options
        ],
    )


def _ranking_options(catalog: Catalog, dimension: str) -> list:
    return [metric for metric in catalog.metrics.values() if dimension in (metric.dimensions or {})]


def detect_without_catalog(question: str) -> IntentOutcome | None:
    """Policy and workspace checks that need no catalog, for sources that are missing."""
    text = _normalize(question)
    structure_message = detect_structure_change(text)
    if structure_message:
        return IntentOutcome(decision="DENIED", message=structure_message)
    for term, explanation in DENIED_TERMS.items():
        if _contains_phrase(text, term):
            return IntentOutcome(decision="DENIED", message=explanation)
    kind = detect_system_question(text)
    if kind:
        return IntentOutcome(decision="CLEAR", system_kind=kind)
    return None


def detect_system_question(text: str) -> str | None:
    """Return the workspace question kind, or None when this is not an application question."""
    for kind, patterns in SYSTEM_QUESTION_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, text):
                return kind
    return None


ROW_CUES = re.compile(
    r"\b(all|every|first|top|last|latest|\d{1,3}|records?|rows?|tuples?|entries|list|browse|display)\b"
)
MEASURE_CUES = re.compile(
    r"\b(how many|count|number of|total|sum|average|avg|mean|revenue|sales|value|amount|rate|units|percentage|share)\b"
)


def _asks_for_rows(text: str, matched_phrase: str, catalog: Catalog) -> bool:
    """True when a metric name match is really a request to see records.

    "Show the first 5 orders" matches the Order count synonym "orders", but the user asked
    for rows. Only a table-like phrase, a listing cue and no measure word qualifies.
    """
    if not matched_phrase:
        return False
    objects = {obj.name.lower() for obj in catalog.objects.values()}
    singular = matched_phrase[:-1] if matched_phrase.endswith("s") else matched_phrase
    if matched_phrase not in objects and singular not in objects:
        return False
    if MEASURE_CUES.search(text):
        return False
    if re.search(r"\b(show|list|display|browse|see|give me|find)\b", text) and ROW_CUES.search(text):
        return True
    return bool(
        re.search(r"\b(show|list|display|find)\b", text)
        and re.search(r"\b(pending|paid|cancelled|refunded|shipped)\b", text)
    )


def detect_capability_gap(text: str) -> tuple[str, str] | None:
    """Return (feature, explanation) when the request asks for functionality we do not offer."""
    for pattern, explanation in NOT_SUPPORTED_FEATURES:
        match = re.search(pattern, text)
        if match:
            return match.group(0), explanation
    return None


STRUCTURAL_WRITE = re.compile(
    r"\b(create|drop|alter|truncate|grant|revoke|rename|update|delete|insert)\b[^?]*\b(table|schema|column|index|view|user|role|database)\b"
)
ADD_SCHEMA = re.compile(
    r"\b(add|remove|drop|delete)\s+(?:a|an|the)?\s*(?:new\s+)?"
    r"(column|constraint|index|table|view|schema|foreign key|primary key)\b"
)
STRUCTURAL_WRITE_MESSAGE = (
    "QueryWise never changes database structure, users or permissions, and it does not run "
    "free-form write SQL. It edits single records through an approved action flow: open Explore, "
    "choose the table, then use New record, Edit or Delete."
)
OBJECT_RENAME = re.compile(
    r"\b(?:rename|move|call)\s+(?:the\s+)?([a-z_][a-z_ ]{2,39}?)\s+"
    r"(?:table\s+|view\s+|collection\s+)?(?:to|into|as)\s+[a-z0-9_]{2,40}\b"
)
OBJECT_RENAME_MESSAGE = (
    "Renaming a table, view or column changes the database structure, and QueryWise only edits "
    "records. An administrator can run the rename in the source database and refresh the schema "
    "in Data sources. To change one record's name instead, name the record, for example "
    "“rename customer 12 to Acme Ltd”. Nothing was changed."
)
RECORD_CUE = re.compile(r"\b(?:named|called|with name|name is|id)\b|\b[a-z_]+\s*#?\d{1,12}\b")


def _renames_an_object(text: str, catalog: Catalog | None) -> bool:
    """True when a rename targets a whole approved object, not one of its records."""
    match = OBJECT_RENAME.search(text)
    if match is None or RECORD_CUE.search(text):
        return False
    if catalog is None:
        return True
    target = match.group(1).strip()
    names: set[str] = set()
    for obj in catalog.objects.values():
        name = obj.name.lower()
        names.update({name, name.replace("_", " ")})
        if name.endswith("s"):
            names.add(name[:-1])
    return target in names


def detect_structure_change(text: str, catalog: Catalog | None = None) -> str | None:
    """The refusal message when a request changes structure instead of data."""
    if STRUCTURAL_WRITE.search(text) or ADD_SCHEMA.search(text):
        return STRUCTURAL_WRITE_MESSAGE
    if _renames_an_object(text, catalog):
        return OBJECT_RENAME_MESSAGE
    return None
BULK_WRITE_MESSAGE = (
    "QueryWise changes one record at a time by its identifier, so a bulk change like this is "
    "refused. Name the record — for example “delete customer 12” or “change the segment of "
    "customer 12 to enterprise” — or open Browse data to edit it there. Nothing was changed."
)


def detect_intent(
    question: str,
    catalog: Catalog,
    resolved: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> IntentOutcome:
    """Deterministic, catalog-grounded intent extraction and ambiguity detection."""
    from . import explore_intent

    resolved = dict(resolved or {})
    text = _normalize(question)

    structure_message = detect_structure_change(text, catalog)
    if structure_message:
        return IntentOutcome(decision="DENIED", message=structure_message)

    # "How do I ..." questions are about using the product, so they win over capability gaps
    # that mention the same noun (for example "how do I import an Excel file").
    help_outcome = explore_intent.detect_help_request(text)
    if help_outcome is not None:
        return help_outcome

    capability_gap = detect_capability_gap(text)
    if capability_gap:
        feature, explanation = capability_gap
        return IntentOutcome(
            decision="NOT_SUPPORTED",
            message=explanation,
            unsupported_parts=[feature],
        )

    action = explore_intent.detect_action_request(question, text, catalog)
    if action is not None:
        draft = action.action
        if (
            draft is not None
            and draft.operation in {"delete", "update"}
            and not draft.key_value
            and not draft.lookup
        ):
            return IntentOutcome(decision="DENIED", message=BULK_WRITE_MESSAGE)
        return action

    for term, explanation in DENIED_TERMS.items():
        if _contains_phrase(text, term):
            return IntentOutcome(decision="DENIED", message=explanation)

    system_kind = detect_system_question(text)
    if system_kind:
        return IntentOutcome(decision="CLEAR", system_kind=system_kind, message="")

    relationship_outcome = explore_intent.detect_relationship_question(question, text, catalog)
    if relationship_outcome is not None:
        return relationship_outcome

    matches = _metric_matches(text, catalog)
    chosen_metric = None
    matched_phrase = ""

    if "metric_key" in resolved and resolved["metric_key"] in catalog.metrics:
        chosen_metric = catalog.metrics[resolved["metric_key"]]
    elif matches:
        longest = max(match[0] for match in matches)
        top = [match for match in matches if match[0] == longest]
        candidates: dict[str, Any] = {}
        for _, phrase, metric in top:
            candidates[metric.key] = metric
            matched_phrase = matched_phrase or phrase
        if len(candidates) > 1:
            options = sorted(candidates.values(), key=lambda metric: metric.business_name)
            names = " and ".join(f"“{metric.business_name}”" for metric in options)
            return IntentOutcome(
                decision="AMBIGUOUS",
                clarification=_metric_choice(
                    options,
                    f"“{question.strip()}” matches {names}. They use different formulas, so the totals will differ.",
                ),
                message="Clarification required: competing metric definitions.",
            )
        chosen_metric = next(iter(candidates.values()))
        if chosen_metric is not None and _asks_for_rows(text, matched_phrase, catalog):
            chosen_metric = None

    if chosen_metric is None:
        explicit_aggregate = bool(
            re.search(r"\b(how many|count|number of|list|show all|show me all|first \d+)\b", text)
        )
        dimension_hits = [
            key
            for key in ("product", "customer", "country", "channel", "category", "segment")
            if any(_contains_phrase(text, hint) for hint in DIMENSION_HINTS.get(key, ()))
        ]
        ranking = any(_contains_phrase(text, word) for word in RANKING_WORDS)
        for dimension in dimension_hits:
            options = _ranking_options(catalog, dimension)
            if len(options) > 1 and (ranking or " by " in f" {text} ") and not explicit_aggregate:
                return IntentOutcome(
                    decision="AMBIGUOUS",
                    clarification=ClarificationSpec(
                        prompt=f"Which measure should rank the {dimension}?",
                        reason=(
                            f"{dimension.title()} can be ranked by more than one approved "
                            "measure, and each gives a different order."
                        ),
                        field="metric_key",
                        options=[
                            ClarificationOption(
                                id=metric.key,
                                label=metric.business_name,
                                description=metric.description,
                                value={"metric_key": metric.key},
                            )
                            for metric in sorted(options, key=lambda metric: metric.business_name)
                        ],
                    ),
                    message="Clarification required: ranking measure not specified.",
                )

        for term, explanation in UNSUPPORTED_CONCEPTS.items():
            if _contains_phrase(text, term):
                return IntentOutcome(decision="UNSUPPORTED", message=explanation, unsupported_parts=[term])

        conversation = explore_intent.detect_conversation(text)
        if conversation:
            return IntentOutcome(decision="CLEAR", message=conversation, answer_kind="conversation")
        for detected in (
            explore_intent.detect_help_request(text),
            explore_intent.detect_schema_question(question, text, catalog),
            explore_intent.detect_exploration(
                question, text, catalog, resolved_object=resolved.get("object")
            ),
        ):
            if detected is not None:
                return detected

        suggestions = ", ".join(
            sorted(metric.business_name.lower() for metric in catalog.metrics.values())[:4]
        )
        return IntentOutcome(
            decision="UNSUPPORTED",
            message=(
                "That question does not match an approved metric in this workspace. "
                f"Approved metrics include {suggestions}. "
                "Ask what metrics are available to see the full list."
            ),
            unsupported_parts=["unmapped_question"],
        )

    metric = chosen_metric
    time_range = parse_time_range(text, now=now)
    if time_range and metric.parameters.get("window_days") and time_range.kind == "relative":
        resolved["window_days"] = time_range.value

    parameter_clarification = _parameter_clarification(metric, resolved)
    if parameter_clarification:
        return IntentOutcome(
            decision="AMBIGUOUS",
            clarification=parameter_clarification,
            message="Clarification required: missing metric parameter.",
        )

    status_filter, status_error = _status_filter(text, metric)
    if status_error:
        return IntentOutcome(decision="UNSUPPORTED", message=status_error, unsupported_parts=["status"])

    assumptions: list[str] = []
    if "window_days" in resolved and metric.parameters.get("window_days"):
        days = int(resolved["window_days"])
        time_range = TimeRange(kind="relative", value=days, unit="day", label=f"Last {days} days")
    if time_range is None:
        if metric.time_column:
            time_range = TimeRange(
                kind="relative",
                value=DEFAULT_PERIOD_DAYS,
                unit="day",
                label=f"Last {DEFAULT_PERIOD_DAYS} days",
            )
            assumptions.append(
                f"No period was specified, so I used the workspace default: the last {DEFAULT_PERIOD_DAYS} days."
            )
        else:
            time_range = TimeRange(kind="all_time", label="All data in this source")

    dimensions = _dimensions(text, metric, metric_phrase=matched_phrase)
    filters: dict[str, Any] = {}
    if status_filter:
        filters.update(status_filter)
    limit = _limit(text)
    ranking = any(_contains_phrase(text, word) for word in RANKING_WORDS)
    if limit is None and ranking and dimensions:
        limit = 10

    if status_filter is None and metric.default_filters:
        assumptions.append(
            f"Applied the approved {metric.business_name.lower()} definition, including its default filters."
        )

    intent = Intent(
        intent=f"{metric.key}_by_{'_'.join(dimensions)}" if dimensions else f"{metric.key}_total",
        source_id=catalog.source.id,
        metric_key=metric.key,
        metric_version=metric.version,
        dimensions=dimensions,
        filters=filters,
        time_range=time_range,
        sort={"field": metric.key, "direction": "desc"} if (dimensions or ranking) else None,
        limit=limit,
        assumptions=assumptions,
        clarification_status="resolved" if resolved else "not_required",
    )
    return IntentOutcome(decision="CLEAR", intent=intent, assumptions=assumptions)
