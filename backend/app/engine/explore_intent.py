"""Intent detection for exploration, help, conversation and data changes.

Split out of `intent.py` so the metric path stays readable. Everything here is still
deterministic and grounded in the approved catalog: a table, column or relationship that is
not approved cannot be selected, and anything the parser cannot pin down becomes a
clarification question instead of a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..schemas import ClarificationOption
from .help import detect_help
from .records import (
    AggregateSpec,
    FilterSpec,
    RecordSpec,
    object_label,
    readable_columns,
)
from .semantic import Catalog

RECORD_WORDS = ("record", "records", "row", "rows", "tuple", "tuples", "entry", "entries", "data")
GEO_COLUMNS = ("country", "region", "city", "state", "market", "location")
NAME_COLUMNS = ("name", "full_name", "company", "customer_name", "product_name")
STATUS_WORDS = {
    "paid": "completed",
    "complete": "completed",
    "completed": "completed",
    "successful": "completed",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "refunded": "refunded",
    "pending": "pending",
    "open": "pending",
    "unpaid": "pending",
    "shipped": "shipped",
    "delivered": "delivered",
    "returned": "returned",
}
GREETING = r"^(hi|hello|hey|good (morning|afternoon|evening)|howdy|yo)\b"
THANKS = r"\b(thanks|thank you|cheers|much appreciated)\b"
NUMERIC_OPS = (
    (r"\b(above|over|greater than|more than|at least)\b", "gt"),
    (r"\b(below|under|less than|at most|cheaper than)\b", "lt"),
)


@dataclass
class ActionDraft:
    """A data-change request before validation. Values are still raw strings here."""

    operation: str
    object_name: str | None = None
    key_field: str | None = None
    key_value: str | None = None
    lookup: dict[str, str] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)


def _objects_in_text(text: str, catalog: Catalog) -> list:
    """Objects mentioned in order of appearance, singular or plural, with or without underscores."""
    found: list[tuple[int, Any]] = []
    for obj in catalog.objects.values():
        candidates = {obj.name.lower(), obj.name.replace("_", " ").lower()}
        singular = obj.name.lower()[:-1] if obj.name.lower().endswith("s") else obj.name.lower()
        candidates.update({singular, singular.replace("_", " ")})
        for candidate in candidates:
            match = re.search(rf"(?<![a-z0-9]){re.escape(candidate)}(?![a-z0-9])", text)
            if match:
                found.append((match.start(), obj))
                break
    found.sort(key=lambda item: item[0])
    seen: set[str] = set()
    ordered = []
    for _, obj in found:
        if obj.name not in seen:
            seen.add(obj.name)
            ordered.append(obj)
    return ordered


def _number(text: str) -> int | None:
    for pattern in (
        r"\b(?:first|top|last|latest)\s+(\d{1,3})\b",
        r"\b(\d{1,3})\s+(?:records|rows|tuples|entries|items|results)\b",
        r"\blimit\s+(\d{1,3})\b",
        r"\b(?:show|give me|display)\s+(\d{1,3})\b",
    ):
        match = re.search(pattern, text)
        if match:
            return max(1, int(match.group(1)))
    return None


POSSESSIVE_RECORD = re.compile(
    r"\b([A-Za-z][\w'’\-]*(?:\s+[A-Za-z][\w'’\-]*){0,3})['’]s\b"
)
NAMED_RECORD = re.compile(
    r"\b(?:named|called|with name|name is)\s+([A-Za-z0-9][A-Za-z0-9 .'’\-]{1,39}?)"
    r"(?=\s+with\s+|\s+and\s+|,|$)",
    re.IGNORECASE,
)
WRITE_VERBS = {
    "change",
    "update",
    "set",
    "edit",
    "modify",
    "rename",
    "delete",
    "remove",
    "archive",
    "purge",
    "move",
    "make",
}
GENERIC_RECORD_WORDS = {
    "record",
    "row",
    "entry",
    "customer",
    "order",
    "product",
    "refund",
    "staff",
    "item",
    "table",
    "data",
    "the",
    "this",
    "that",
}
NUMERIC_TYPES = {"integer", "int", "bigint", "smallint", "real", "float", "double", "numeric", "decimal", "number"}


def _column_named(text: str, obj, names: tuple[str, ...]):
    for column in readable_columns(obj):
        pattern = rf"(?<![a-z0-9]){re.escape(column.name.lower())}(?![a-z0-9])"
        if column.name.lower() in names and re.search(pattern, text):
            return column
    return None


def _table_from_field_cues(text: str, catalog: Catalog):
    """Guess the table a change means when the user named a field but no table.

    "Change Nadia Fischer's segment to enterprise" names a column, not a table. Only a
    single table holding every mentioned column qualifies; a tie means we ask instead.
    """
    words = set(re.findall(r"[a-z_]{3,30}", text))
    scored = []
    for obj in catalog.objects.values():
        if obj.kind != "table":
            continue
        columns = {column.name.lower() for column in obj.columns if not column.is_excluded}
        hits = words & columns
        if hits:
            scored.append((len(hits), obj))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def _lookup_from_text(question: str, obj) -> dict[str, str]:
    """Read the record a change names by value, for example "the customer Nadia Fischer".

    Data changes are scoped to one record, so this only reports what the user said. Turning
    it into a key happens in the Action Engine, which refuses to guess.
    """
    if obj is None:
        return {}
    writable = {column.name.lower() for column in obj.columns if not column.is_excluded}
    targets = [column for column in NAME_COLUMNS if column in writable]
    if not targets:
        targets = [
            column.name.lower()
            for column in obj.columns
            if not column.is_excluded and column.data_type.lower() in {"text", "varchar", "string"}
        ]
    if not targets:
        return {}
    for pattern in (POSSESSIVE_RECORD, NAMED_RECORD):
        match = pattern.search(question)
        if not match:
            continue
        words = match.group(1).split()
        while len(words) > 1 and words[0].lower() in WRITE_VERBS:
            words.pop(0)
        value = " ".join(words).strip().strip(".").strip()
        if not value or value.lower() in GENERIC_RECORD_WORDS or value.lower() in targets:
            continue
        return {targets[0]: value}
    return {}


def _numeric_columns(obj) -> list:
    return [
        column
        for column in readable_columns(obj)
        if column.data_type.lower().split("(")[0] in NUMERIC_TYPES
    ]


def _text_columns(obj) -> list:
    return [
        column
        for column in readable_columns(obj)
        if column.data_type.lower() not in {"integer", "int", "real", "float", "boolean"}
    ]


def _quoted_value(text: str, start: int) -> str | None:
    """Read the value after a keyword, stopping at a clause boundary."""
    remainder = text[start:]
    match = re.match(r"[\s:=]*['\"]?([^'\"?,;]+?)['\"]?\s*(?:$|[.,;]|\band\b|\bwith\b|\bwhere\b|\bthat\b)", remainder)
    if not match:
        return None
    value = match.group(1).strip()
    return value or None


def _filters_from_text(question: str, text: str, obj) -> tuple[list[FilterSpec], str | None]:
    """Extract simple, explicit filters. Returns (filters, error) — never guesses a column."""
    filters: list[FilterSpec] = []
    columns = {column.name.lower(): column for column in readable_columns(obj)}

    explicit = re.search(
        r"\b([a-z_]{3,30})\s+(?:is|=|equals)\s+['\"]?([^'\"?,;]{1,40})", text
    )
    if explicit and explicit.group(1) in columns:
        filters.append(FilterSpec(column=explicit.group(1), op="eq", value=explicit.group(2).strip()))

    for pattern, op in NUMERIC_OPS:
        numeric = re.search(rf"\b([a-z_]{{3,30}})\s+{pattern}\s+([\d.,]+)", text)
        if numeric and numeric.group(1) in columns:
            filters.append(
                FilterSpec(column=numeric.group(1), op=op, value=numeric.group(2).replace(",", ""))
            )
            break

    place = re.search(r"\b(?:from|in)\s+([A-Za-z][A-Za-z \-]{1,30})", question)
    if place:
        geo = next((columns[name] for name in GEO_COLUMNS if name in columns), None)
        if geo is not None:
            value = place.group(1).strip().split(" ")[0]
            filters.append(FilterSpec(column=geo.name, op="like", value=value))

    named = re.search(r"\b(?:named|called|name is)\s+([A-Za-z0-9@._\- ]{2,40})", question)
    if named:
        name_column = next((columns[name] for name in NAME_COLUMNS if name in columns), None)
        if name_column is not None:
            filters.append(FilterSpec(column=name_column.name, op="like", value=named.group(1).strip()))

    status_column = columns.get("status") or columns.get("order_status") or columns.get("state")
    if status_column is not None:
        for word, value in STATUS_WORDS.items():
            if re.search(rf"(?<![a-z]){word}(?![a-z])", text):
                if not any(item.column == status_column.name for item in filters):
                    filters.append(FilterSpec(column=status_column.name, op="eq", value=value))
                break

    deduped: list[FilterSpec] = []
    seen: set[str] = set()
    for item in filters:
        if item.column not in seen:
            seen.add(item.column)
            deduped.append(item)
    return deduped, None


def _group_by(text: str, obj) -> list[str]:
    match = re.search(r"\b(?:group(?:ed)? by|by|per)\s+([a-z_ ]{2,30})", text)
    if not match:
        return []
    target = match.group(1).strip().replace(" ", "_")
    for column in readable_columns(obj):
        if column.name.lower() == target:
            return [column.name]
    return []


def _aggregate(question: str, text: str, obj) -> tuple[AggregateSpec | None, str | None]:
    numeric = _numeric_columns(obj)
    mentioned = next(
        (
            column
            for column in numeric
            if re.search(rf"(?<![a-z0-9]){re.escape(column.name.lower())}(?![a-z0-9])", text)
        ),
        None,
    )

    if re.search(r"\b(how many|count|number of|total number of)\b", text):
        return AggregateSpec(function="count", column=None, alias="count"), None
    if re.search(r"\b(average|avg|mean)\b", text):
        column = mentioned or (numeric[0] if len(numeric) == 1 else None)
        if column is None:
            return None, "Which number should I average?"
        return AggregateSpec(function="avg", column=column.name, alias=f"avg_{column.name}"), None
    if re.search(r"\b(total|sum|combined|altogether)\b", text):
        column = mentioned or (numeric[0] if len(numeric) == 1 else None)
        if column is None:
            return None, "Which number should I add up?"
        return AggregateSpec(function="sum", column=column.name, alias=f"sum_{column.name}"), None
    if re.search(r"\b(highest|largest|biggest|maximum|most expensive)\b", text):
        column = mentioned or (numeric[0] if len(numeric) == 1 else None)
        if column is None:
            return None, "Which number should I look at?"
        return AggregateSpec(function="max", column=column.name, alias=f"max_{column.name}"), None
    if re.search(r"\b(lowest|smallest|cheapest|minimum)\b", text):
        column = mentioned or (numeric[0] if len(numeric) == 1 else None)
        if column is None:
            return None, "Which number should I look at?"
        return AggregateSpec(function="min", column=column.name, alias=f"min_{column.name}"), None
    return None, None


def _table_clarification(catalog: Catalog, prompt: str, reason: str):
    from .intent import ClarificationSpec

    objects = sorted(catalog.objects.values(), key=lambda obj: obj.name)[:6]
    return ClarificationSpec(
        prompt=prompt,
        reason=reason,
        field="object",
        options=[
            ClarificationOption(
                id=obj.name,
                label=object_label(obj.name).title(),
                description=f"{obj.kind.title()} · {len(obj.columns)} columns",
                value={"object": obj.name},
            )
            for obj in objects
        ],
    )


def _numeric_clarification(obj, prompt: str):
    from .intent import ClarificationSpec

    return ClarificationSpec(
        prompt=prompt,
        reason=f"{object_label(obj.name).title()} has more than one numeric column, and they mean different things.",
        field="column",
        options=[
            ClarificationOption(
                id=column.name,
                label=column.name.replace("_", " ").title(),
                description=column.data_type,
                value={"column": column.name},
            )
            for column in _numeric_columns(obj)[:6]
        ],
    )


def detect_schema_question(question: str, text: str, catalog: Catalog):
    """Schema questions: describe one table, or explain the whole structure."""
    from .intent import IntentOutcome

    if re.search(r"\b(relationship|relationships|joins?|foreign keys?)\b", text) and re.search(
        r"\b(what|which|list|show|explain|describe)\b", text
    ):
        return IntentOutcome(decision="CLEAR", system_kind="relationships_information")

    describes = re.search(r"\b(explain|describe|structure of|schema of|columns of|fields of)\b", text)
    if not describes:
        return None

    mentioned = _objects_in_text(text, catalog)
    if mentioned:
        return IntentOutcome(
            decision="CLEAR", system_kind="table_schema", object_name=mentioned[0].name
        )
    if re.search(r"\b(database|source|schema|structure)\b", text):
        return IntentOutcome(decision="CLEAR", system_kind="schema_overview")
    if catalog.objects:
        return IntentOutcome(
            decision="AMBIGUOUS",
            clarification=_table_clarification(
                catalog,
                "Which table should I describe?",
                "You asked for a table structure but did not name the table.",
            ),
            message="Clarification required: table not specified.",
        )
    return None


def detect_conversation(text: str) -> str | None:
    """Small talk is answered as small talk, never as an unsupported data request."""
    words = text.split()
    if re.match(GREETING, text) and len(words) <= 8:
        return (
            "Hello. Ask me about your connected data in plain language: metrics, records, "
            "filters or the workspace itself. Say “what can you do” for the full list."
        )
    if re.search(THANKS, text) and len(words) <= 8:
        return "You are welcome. Ask another question whenever you are ready."
    if text.strip() in {"ok", "okay", "great", "perfect", "nice", "good", "cool"}:
        return "Ask another question whenever you are ready."
    return None


def detect_exploration(
    question: str, text: str, catalog: Catalog, resolved_object: str | None = None
):
    """Records, aggregates and joins over approved objects. None when this is not that kind of request."""
    from .intent import IntentOutcome

    mentioned = _objects_in_text(text, catalog)
    if not mentioned and resolved_object and resolved_object.lower() in catalog.objects:
        mentioned = [catalog.objects[resolved_object.lower()]]
    asks_for_rows = any(re.search(rf"(?<![a-z]){word}(?![a-z])", text) for word in RECORD_WORDS)
    wants_records = asks_for_rows or bool(re.search(r"\b(show|list|display|find|give me|see|browse)\b", text))
    aggregate_signal = bool(
        re.search(r"\b(how many|count|number of|total|sum|average|avg|mean|highest|lowest|largest|smallest)\b", text)
    )

    if not mentioned:
        if asks_for_rows and wants_records:
            return IntentOutcome(
                decision="AMBIGUOUS",
                clarification=_table_clarification(
                    catalog,
                    "Which table would you like to look at?",
                    "The request asks for records but does not name a table.",
                ),
                message="Clarification required: table not specified.",
            )
        return None

    base = mentioned[0]
    if len(mentioned) > 1 and re.search(r"\b(with|and|including|alongside)\b", text):
        return _relationship_outcome(text, base, mentioned[1], catalog)

    if not (wants_records or aggregate_signal):
        return None

    if base.kind not in {"table", "view"}:
        return None

    filters, _error = _filters_from_text(question, text, base)
    group_by = _group_by(text, base)

    if aggregate_signal and not asks_for_rows:
        aggregate, prompt = _aggregate(question, text, base)
        if aggregate is None and prompt:
            return IntentOutcome(
                decision="AMBIGUOUS",
                clarification=_numeric_clarification(base, prompt),
                message="Clarification required: measure not specified.",
            )
        if aggregate is not None:
            if group_by:
                spec = RecordSpec(object_name=base.name, aggregates=[aggregate], group_by=group_by, limit=50)
            else:
                spec = RecordSpec(object_name=base.name, aggregates=[aggregate], limit=1)
            return IntentOutcome(
                decision="CLEAR",
                records=spec,
                object_name=base.name,
                answer_kind="aggregate",
            )

    distinct = bool(re.search(r"\b(distinct|unique|different)\b", text))
    spec = RecordSpec(
        object_name=base.name,
        filters=filters,
        limit=_number(text) or 20,
        distinct=distinct,
        sort_column=_sort_column(text, base),
    )
    return IntentOutcome(decision="CLEAR", records=spec, object_name=base.name, answer_kind="records")


def _sort_column(text: str, obj):
    match = re.search(r"\b(?:sorted|ordered|sort|order)\s+by\s+([a-z_ ]{2,30})", text)
    if not match:
        return None
    target = match.group(1).strip().replace(" ", "_")
    for column in readable_columns(obj):
        if column.name.lower() == target:
            return column.name
    return None


def _relationship_outcome(text: str, base, other, catalog: Catalog):
    from .intent import IntentOutcome

    approved = False
    for relationship in catalog.relationships:
        pair = {relationship.left_object.lower(), relationship.right_object.lower()}
        if pair == {base.name.lower(), other.name.lower()}:
            approved = True
            break
    if not approved:
        return IntentOutcome(
            decision="UNSUPPORTED",
            message=(
                f"There is no approved relationship between {object_label(base.name)} and "
                f"{object_label(other.name)}, so I cannot join them safely. An administrator can "
                "declare the relationship in the semantic catalog."
            ),
            unsupported_parts=["relationship"],
        )

    spec = RecordSpec(
        object_name=base.name,
        columns=[column.name for column in readable_columns(base)][:6],
        limit=_number(text) or 20,
        join_object=other.name,
    )
    return IntentOutcome(
        decision="CLEAR", records=spec, object_name=base.name, answer_kind="relationship"
    )


def detect_action_request(question: str, text: str, catalog: Catalog):
    """Recognise a data-change request and hand a draft to the Action Engine.

    Nothing is executed here. The draft is validated, previewed and only then confirmed.
    """
    from .intent import IntentOutcome

    # "Show customers named Delete Me" is a read that happens to contain a write verb.
    listing = bool(re.search(r"\b(show|find|list|display|which|what)\b", text)) and bool(
        re.search(r"\b(named|called|with name|name is)\b", text)
    )
    if listing:
        return None

    operation = None
    if re.search(r"\b(delete|remove|archive|purge)\b", text):
        operation = "delete"
    elif re.search(r"\b(update|change|set|edit|modify|rename)\b", text):
        operation = "update"
    elif re.search(r"\b(create|add|insert|register|new)\b", text):
        operation = "create"
    if operation is None:
        return None

    if re.search(r"\b(table|index|view|database|schema|user|role|column)\b", text) and re.search(
        r"\b(create|drop|alter|grant|revoke|truncate)\b", text
    ):
        return IntentOutcome(
            decision="DENIED",
            message=(
                "QueryWise changes records through an approved action flow. Creating or altering "
                "tables, users or schemas is outside what this application does."
            ),
        )

    mentioned = _objects_in_text(text, catalog)
    if not mentioned and operation in {"update", "delete"}:
        inferred = _table_from_field_cues(text, catalog)
        if inferred is not None:
            mentioned = [inferred]
    draft = ActionDraft(operation=operation, object_name=mentioned[0].name if mentioned else None)
    if draft.object_name is None:
        draft.missing.append("table")

    raw = question.strip()
    if operation in {"update", "delete"}:
        key = re.search(r"\b([a-z_]{2,30})\s*(?:#|id\s*)?(?:=|is)?\s*(\d{1,12})\b", text)
        if key and mentioned:
            column = next(
                (column for column in mentioned[0].columns if column.name.lower() == key.group(1)),
                None,
            )
            if column is None:
                for candidate in mentioned[0].columns:
                    if candidate.is_primary_key:
                        column = candidate
                        break
            if column is not None:
                draft.key_field = column.name
                draft.key_value = key.group(2)
        if draft.key_field is None:
            primary = None
            if mentioned:
                primary = next((column for column in mentioned[0].columns if column.is_primary_key), None)
            if primary is not None:
                draft.key_field = primary.name
        draft.lookup = _lookup_from_text(question, mentioned[0] if mentioned else None)
        if draft.key_value is None and not draft.lookup:
            draft.missing.append("record identifier")

    if operation == "update":
        without_record = re.sub(r"\b[a-z_]+\s*#?\d{1,12}\b", " ", raw, flags=re.IGNORECASE)
        assignment = re.search(
            r"\b([a-z_]{3,30})\s+(?:of\s+[^,;]{0,40}?\s+)?to\s+([^,;]{1,60})",
            without_record,
            re.IGNORECASE,
        )
        if assignment:
            field = assignment.group(1).strip().lower()
            value = assignment.group(2).strip()
            known = {column.name.lower() for column in (mentioned[0].columns if mentioned else [])}
            if field not in known and re.search(r"\b(rename|call)\b", text) and "name" in known:
                field = "name"
            draft.values[field] = value
        elif not draft.values:
            draft.missing.append("new values")

    if operation == "create":
        writable = {
            column.name.lower()
            for column in (mentioned[0].columns if mentioned else [])
            if not column.is_excluded
        }
        named = re.search(
            r"\b(?:named|called)\s+([A-Za-z0-9 .'\-]{2,40}?)"
            r"(?=\s+with\s+|\s+and\s+|\s+priced?\b|\s+costs?\b|\s+for\s+|\s+at\s+|,|$)",
            raw,
            re.IGNORECASE,
        )
        if named and "name" in writable:
            draft.values["name"] = named.group(1).strip()
        elif "name" in writable and "name" not in draft.values:
            leading = re.search(
                r"\b(?i:create|add|insert|register)\s+(?:a|an|the)?\s*(?:new\s+)?"
                r"(?:[a-z_]{3,30}\s+)?([A-Z][\w'’\-]*(?:\s+[A-Z][\w'’\-]*){0,2})\b",
                raw,
            )
            if leading and leading.group(1).strip().lower() not in GENERIC_RECORD_WORDS:
                draft.values["name"] = leading.group(1).strip()

        # "with country Spain and segment consumer", "name=Ada", "email: ada@x.test"
        for pair in re.finditer(
            r"\bwith\s+([a-z_]{3,30})\s+([A-Za-z0-9@._\-]+(?: [A-Za-z0-9@._\-]+)*?)(?=\s+and\s+|,|$)",
            raw,
            re.IGNORECASE,
        ):
            column = pair.group(1).strip().lower()
            if column in writable and column not in draft.values:
                draft.values[column] = pair.group(2).strip()
        for segment in re.split(r"\s*(?:,|;|\band\b)\s*", raw):
            pair = re.match(r"^\s*([a-z_]{3,30})\s*(?:=|:|\s)\s*(.+?)\s*$", segment, re.IGNORECASE)
            if not pair:
                continue
            column = pair.group(1).strip().lower()
            if column in writable and column not in draft.values:
                draft.values[column] = pair.group(2).strip()
        numeric = [
            column
            for column in (mentioned[0].columns if mentioned else [])
            if column.name.lower() in writable and column.data_type.lower() in NUMERIC_TYPES
        ]
        amount = re.search(
            r"\b(?:priced?\s+at|priced|costs?|price\s+(?:of|is)|price|amount\s+(?:of|is)|"
            r"of|for)\s*\$?\s*(\d+(?:\.\d+)?)\b",
            raw,
            re.IGNORECASE,
        )
        if amount and numeric:
            target = next(
                (
                    column
                    for column in numeric
                    if "price" in column.name.lower() or "amount" in column.name.lower()
                ),
                numeric[0] if len(numeric) == 1 else None,
            )
            if target is not None and target.name.lower() not in draft.values:
                draft.values[target.name.lower()] = amount.group(1)
        # "for order 30" identifies the parent row of a child table.
        for reference in re.finditer(r"\b([a-z_]{3,30})\s*#?(\d{1,12})\b", text):
            foreign = f"{reference.group(1)}_id"
            if foreign in writable and foreign not in draft.values:
                draft.values[foreign] = reference.group(2)
        if not draft.values:
            draft.missing.append("field values")

    return IntentOutcome(decision="CLEAR", action=draft, object_name=draft.object_name, answer_kind="action")


def detect_relationship_question(question: str, text: str, catalog: Catalog):
    """Two approved tables plus a join cue. Checked before metric matching so a join is not
    silently answered as a single-table metric."""

    mentioned = _objects_in_text(text, catalog)
    if len(mentioned) < 2:
        return None
    if not re.search(r"\b(with|and|including|alongside|against|versus|vs)\b", text):
        return None
    if re.search(r"\b(how many|count|average|total|sum|revenue|sales)\b", text):
        return None
    return _relationship_outcome(text, mentioned[0], mentioned[1], catalog)


def detect_help_request(text: str):
    from .intent import IntentOutcome

    topic = detect_help(text)
    if topic is None:
        return None
    return IntentOutcome(decision="CLEAR", help_key=topic.key, answer_kind="help")
