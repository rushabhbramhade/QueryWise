"""Bounded, parameterized record access over approved objects only.

The exploration path exists because users legitimately ask for records ("show the first 20
orders") and not only for governed metrics. It is still a read path: every identifier comes
from approved metadata, every value is bound, and the generated SQL passes the same
`guard.validate_sql` used by the metric planner before it can run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from ..models import ColumnMetadata, DataObject
from .semantic import Catalog

ALLOWED_OPS = {
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "like",
    "in",
    "between",
    "is_null",
    "not_null",
}

AGGREGATE_FUNCTIONS = {"count", "sum", "avg", "min", "max"}
NUMERIC_TYPES = {"integer", "int", "bigint", "smallint", "real", "float", "double", "numeric", "decimal", "number"}
BOOLEAN_TYPES = {"boolean", "bool"}
TEXT_TYPES = {"text", "varchar", "char", "string", "uuid", "json", "enum", "timestamp", "datetime", "date", "time"}

MAX_PAGE_SIZE = 200
MAX_OFFSET = 100_000


class RecordsError(Exception):
    """A request the record builder will not execute. The message is safe to show a user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class FilterSpec:
    column: str
    op: str
    value: Any = None


@dataclass
class AggregateSpec:
    function: str
    column: str | None = None
    alias: str = "value"


@dataclass
class RecordSpec:
    """A validated-by-construction description of one bounded read over one object."""

    object_name: str
    columns: list[str] = field(default_factory=list)
    filters: list[FilterSpec] = field(default_factory=list)
    aggregates: list[AggregateSpec] = field(default_factory=list)
    group_by: list[str] = field(default_factory=list)
    distinct: bool = False
    sort_column: str | None = None
    sort_direction: str = "desc"
    limit: int = 20
    offset: int = 0
    join_object: str | None = None

    @property
    def is_aggregate(self) -> bool:
        return bool(self.aggregates)


@dataclass
class RecordPlan:
    sql: str
    params: dict[str, Any]
    labels: dict[str, str]
    columns: list[dict[str, str]]
    object_name: str
    object_label: str
    limit: int
    offset: int
    is_aggregate: bool
    filters_applied: list[dict[str, Any]] = field(default_factory=list)
    group_by: list[str] = field(default_factory=list)
    join_object: str | None = None
    join_label: str | None = None


def object_label(name: str) -> str:
    return name.replace("_", " ")


def resolve_object(catalog: Catalog, name: str) -> DataObject:
    key = name.strip().lower()
    obj = catalog.objects.get(key)
    if obj is not None:
        return obj
    singular = key[:-1] if key.endswith("s") else f"{key}s"
    obj = catalog.objects.get(singular)
    if obj is not None:
        return obj
    raise RecordsError(
        "OBJECT_NOT_IN_SCOPE",
        f"“{name}” is not an approved table in this workspace. Ask what tables are available.",
    )


def resolve_column(obj: DataObject, name: str) -> ColumnMetadata:
    lowered = name.strip().lower()
    for column in obj.columns:
        if column.name.lower() == lowered:
            return column
    raise RecordsError(
        "COLUMN_NOT_IN_SCOPE",
        f"“{name}” is not an approved column of {object_label(obj.name)}.",
    )


def readable_columns(obj: DataObject) -> list[ColumnMetadata]:
    return [column for column in obj.columns if not column.is_excluded and column.sensitivity != "credential"]


def _is_numeric(column: ColumnMetadata) -> bool:
    return column.data_type.lower() in NUMERIC_TYPES


def _is_boolean(column: ColumnMetadata) -> bool:
    return column.data_type.lower() in BOOLEAN_TYPES


def _is_date(column: ColumnMetadata) -> bool:
    lowered = column.data_type.lower()
    return "date" in lowered or "time" in lowered


def coerce_value(column: ColumnMetadata, value: Any) -> Any:
    """Reject values the column cannot hold instead of letting the database guess."""
    if value is None:
        return None
    if isinstance(value, bool) and not _is_boolean(column):
        raise RecordsError("VALUE_TYPE_MISMATCH", f"{column.name} does not accept true/false values.")
    if _is_numeric(column):
        if isinstance(value, bool):
            raise RecordsError("VALUE_TYPE_MISMATCH", f"{column.name} needs a number.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise RecordsError("VALUE_TYPE_MISMATCH", f"“{value}” is not a number for {column.name}.") from exc
        return int(number) if number.is_integer() and "int" in column.data_type.lower() else number
    if _is_boolean(column):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
        raise RecordsError("VALUE_TYPE_MISMATCH", f"{column.name} needs true or false.")
    if _is_date(column):
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        text = str(value).strip()
        try:
            datetime.fromisoformat(text)
        except ValueError as exc:
            raise RecordsError(
                "VALUE_TYPE_MISMATCH", f"“{value}” is not an ISO date for {column.name}."
            ) from exc
        return text
    if isinstance(value, (int, float)):
        return str(value)
    return str(value).strip()


def _comparison(alias: str, column: ColumnMetadata, spec: FilterSpec, params: dict[str, Any], index: int) -> str:
    name = f'{alias}."{column.name}"'
    key = f"f{index}"
    if spec.op == "is_null":
        return f"{name} IS NULL"
    if spec.op == "not_null":
        return f"{name} IS NOT NULL"
    if spec.op == "in":
        values = spec.value if isinstance(spec.value, (list, tuple)) else [spec.value]
        if not values:
            raise RecordsError("FILTER_VALUE_MISSING", f"{column.name} needs at least one value.")
        if len(values) > 50:
            raise RecordsError("FILTER_TOO_BROAD", "Too many values in one filter.")
        coerced = [coerce_value(column, value) for value in values]
        keys = []
        for offset, value in enumerate(coerced):
            params[f"{key}_{offset}"] = value
            keys.append(f":{key}_{offset}")
        return f"{name} IN ({', '.join(keys)})"
    if spec.op == "between":
        values = spec.value if isinstance(spec.value, (list, tuple)) else []
        if len(values) != 2:
            raise RecordsError("FILTER_VALUE_MISSING", f"{column.name} needs two values for a range.")
        params[f"{key}_a"] = coerce_value(column, values[0])
        params[f"{key}_b"] = coerce_value(column, values[1])
        return f"{name} BETWEEN :{key}_a AND :{key}_b"
    if spec.op == "like":
        params[key] = f"%{coerce_value(column, spec.value)}%"
        return f"LOWER({name}) LIKE LOWER(:{key})"
    operator = {
        "eq": "=",
        "neq": "!=",
        "gt": ">",
        "gte": ">=",
        "lt": "<",
        "lte": "<=",
    }.get(spec.op)
    if operator is None:
        raise RecordsError("FILTER_OPERATOR_UNSUPPORTED", f"The filter {spec.op} is not supported.")
    params[key] = coerce_value(column, spec.value)
    return f"{name} {operator} :{key}"


def _join_clause(catalog: Catalog, base: DataObject, join: DataObject) -> tuple[str, str, str]:
    """Find an approved relationship between two objects. Never guesses a join path."""
    for relationship in catalog.relationships:
        if relationship.approval_status != "approved":
            continue
        left = (relationship.left_object.lower(), relationship.left_column.lower())
        right = (relationship.right_object.lower(), relationship.right_column.lower())
        if left[0] == base.name.lower() and right[0] == join.name.lower():
            return relationship.left_column, relationship.right_column, relationship.id
        if right[0] == base.name.lower() and left[0] == join.name.lower():
            return relationship.right_column, relationship.left_column, relationship.id
    raise RecordsError(
        "RELATIONSHIP_NOT_APPROVED",
        f"There is no approved relationship between {object_label(base.name)} and {object_label(join.name)}. "
        "An administrator can declare it in the semantic catalog.",
    )


def build_record_plan(
    spec: RecordSpec, catalog: Catalog, max_rows: int = 500, default_limit: int = 20
) -> RecordPlan:
    """Render one bounded SELECT. Raises RecordsError when the request cannot be executed safely."""
    base = resolve_object(catalog, spec.object_name)
    if base.kind not in {"table", "view"}:
        raise RecordsError("OBJECT_NOT_READABLE", f"{object_label(base.name)} cannot be queried.")

    limit = max(1, min(int(spec.limit or default_limit), min(max_rows, MAX_PAGE_SIZE)))
    offset = max(0, min(int(spec.offset or 0), MAX_OFFSET))
    if spec.aggregates and offset:
        raise RecordsError("PAGINATION_UNSUPPORTED", "Aggregated results cannot be paginated.")

    select_parts: list[str] = []
    labels: dict[str, str] = {}
    columns_meta: list[dict[str, str]] = []

    join_object: DataObject | None = None
    join_on = ""
    join_label: str | None = None
    if spec.join_object:
        join_object = resolve_object(catalog, spec.join_object)
        if join_object.name.lower() == base.name.lower():
            raise RecordsError("JOIN_INVALID", "A table cannot be joined to itself here.")
        left_column, right_column, _relationship_id = _join_clause(catalog, base, join_object)
        join_on = f't."{left_column}" = j."{right_column}"'
        join_label = object_label(join_object.name)
        select_parts.append(f'j."{right_column}" AS "related_{join_object.name}_id"')
        labels[f"related_{join_object.name}_id"] = f"{join_label} id"
        columns_meta.append({"name": f"related_{join_object.name}_id", "label": f"{join_label} id", "type": "number"})

    if spec.aggregates:
        for aggregate in spec.aggregates:
            function = aggregate.function.lower()
            if function not in AGGREGATE_FUNCTIONS:
                raise RecordsError("AGGREGATE_UNSUPPORTED", f"{function} is not an approved aggregation.")
            alias = aggregate.alias or f"{function}_value"
            if function == "count" and not aggregate.column:
                select_parts.append(f"COUNT(*) AS \"{alias}\"")
                labels[alias] = "Count"
                columns_meta.append({"name": alias, "label": "Count", "type": "number"})
                continue
            column = resolve_column(base, aggregate.column or "")
            if column.is_excluded or column.sensitivity == "credential":
                raise RecordsError("COLUMN_NOT_IN_SCOPE", f"{column.name} is not available.")
            if function in {"sum", "avg"} and not _is_numeric(column):
                raise RecordsError(
                    "AGGREGATE_UNSUPPORTED", f"{function.upper()} needs a numeric column, and {column.name} is not one."
                )
            select_parts.append(f'{function.upper()}(t."{column.name}") AS "{alias}"')
            label = f"{function.upper()} of {column.name.replace('_', ' ')}"
            labels[alias] = label
            columns_meta.append({"name": alias, "label": label, "type": "number"})
        for name in spec.group_by:
            column = resolve_column(base, name)
            select_parts.insert(0, f't."{column.name}" AS "{column.name}"')
            labels[column.name] = column.name.replace("_", " ").title()
            columns_meta.insert(
                0,
                {
                    "name": column.name,
                    "label": labels[column.name],
                    "type": "number" if _is_numeric(column) else "text",
                },
            )
    else:
        requested = spec.columns or [column.name for column in readable_columns(base)][:24]
        for name in requested:
            column = resolve_column(base, name)
            if column.is_excluded or column.sensitivity == "credential":
                raise RecordsError("COLUMN_NOT_IN_SCOPE", f"{column.name} is excluded from this workspace.")
            select_parts.append(f't."{column.name}" AS "{column.name}"')
            labels[column.name] = column.name.replace("_", " ").title()
            columns_meta.append(
                {"name": column.name, "label": labels[column.name], "type": "number" if _is_numeric(column) else "text"}
            )

    if not select_parts:
        raise RecordsError("NO_COLUMNS", f"{object_label(base.name)} has no readable columns in this workspace.")

    where_parts: list[str] = []
    params: dict[str, Any] = {}
    filters_applied: list[dict[str, Any]] = []
    for index, spec_filter in enumerate(spec.filters):
        column = resolve_column(base, spec_filter.column)
        if column.is_excluded or column.sensitivity == "credential":
            raise RecordsError("COLUMN_NOT_IN_SCOPE", f"{column.name} is excluded from this workspace.")
        where_parts.append(_comparison("t", column, spec_filter, params, index))
        filters_applied.append(
            {
                "column": column.name,
                "op": spec_filter.op,
                "value": spec_filter.value,
            }
        )

    sql = f'SELECT {"DISTINCT " if spec.distinct else ""}{", ".join(select_parts)} FROM "{base.name}" t'
    if join_object is not None:
        sql += f' LEFT JOIN "{join_object.name}" j ON {join_on}'
    if where_parts:
        sql += " WHERE " + " AND ".join(where_parts)
    if spec.group_by:
        sql += " GROUP BY " + ", ".join(str(index + 1) for index in range(len(spec.group_by)))
        sql += " ORDER BY 1 ASC"
    elif spec.aggregates:
        sql += " ORDER BY 1 DESC"
    elif spec.sort_column:
        column = resolve_column(base, spec.sort_column)
        direction = "ASC" if str(spec.sort_direction).lower() == "asc" else "DESC"
        sql += f' ORDER BY t."{column.name}" {direction}'
    else:
        keys = [column.name for column in base.columns if column.is_primary_key]
        if keys:
            sql += f' ORDER BY t."{keys[0]}" DESC'
    sql += f" LIMIT {limit}"
    if offset and not spec.aggregates:
        sql += f" OFFSET {offset}"

    return RecordPlan(
        sql=sql,
        params=params,
        labels=labels,
        columns=columns_meta,
        object_name=base.name,
        object_label=object_label(base.name),
        limit=limit,
        offset=offset,
        is_aggregate=spec.is_aggregate,
        filters_applied=filters_applied,
        group_by=list(spec.group_by),
        join_object=join_object.name if join_object else None,
        join_label=join_label,
    )
