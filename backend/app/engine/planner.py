from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from ..models import MetricDefinition
from ..schemas import Intent


@dataclass
class Plan:
    sql: str
    params: dict[str, object]
    dimensions: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    time_start: datetime | None = None
    time_end: datetime | None = None
    filters_applied: dict[str, object] = field(default_factory=dict)


_UNIT_DAYS = {"day": 1, "week": 7}


def _shift_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 - months
    year = moment.year + index // 12
    month = index % 12 + 1
    return moment.replace(
        year=year, month=month, day=1, hour=0, minute=0, second=0, microsecond=0
    )


def resolve_period(intent: Intent, now: datetime | None = None) -> tuple[datetime | None, datetime | None]:
    now = now or datetime.now(UTC)
    period = intent.time_range
    if period.kind == "all_time":
        return None, None
    if period.kind == "absolute" and period.start and period.end:
        return datetime.fromisoformat(period.start), datetime.fromisoformat(period.end)
    if period.kind == "relative" and period.value and period.unit:
        if period.unit == "month":
            return _shift_months(now, period.value - 1), now
        if period.unit == "quarter":
            return _shift_months(now, (period.value - 1) * 3), now
        if period.unit == "year":
            return _shift_months(now, (period.value - 1) * 12), now
        return now - timedelta(days=period.value * _UNIT_DAYS[period.unit]), now
    return None, None


def build_plan(intent: Intent, metric: MetricDefinition, now: datetime | None = None) -> Plan:
    """Render a single-statement SELECT from the structured intent. Values are always bound."""
    if metric.dialect != metric.dialect.lower():  # pragma: no cover - defensive
        raise ValueError("metric dialect must be lowercase")

    select_parts: list[str] = []
    labels: dict[str, str] = {}
    for key in intent.dimensions:
        spec = (metric.dimensions or {}).get(key)
        if not spec:
            raise ValueError(f"dimension {key} is not defined for metric {metric.key}")
        select_parts.append(f"{spec['sql']} AS {key}")
        labels[key] = spec.get("label", key.replace("_", " ").title())
    select_parts.append(f"{metric.expression} AS {metric.key}")
    labels[metric.key] = metric.business_name

    where_parts: list[str] = []
    params: dict[str, object] = {}
    filters_applied: dict[str, object] = {}

    explicit_status = intent.filters.get("status")
    for default_filter in metric.default_filters or []:
        if explicit_status and "status" in default_filter.lower():
            continue
        where_parts.append(f"({default_filter})")

    if explicit_status:
        allowed = (metric.filter_values or {}).get("status", [])
        if explicit_status not in allowed:
            raise ValueError("status filter is not permitted by the metric definition")
        status_column = metric.status_column or "status"
        where_parts.append(f"{status_column} = :status_value")
        params["status_value"] = explicit_status
        filters_applied["status"] = explicit_status

    time_start, time_end = resolve_period(intent, now=now)
    if time_start and time_end and metric.time_column:
        where_parts.append(f"{metric.time_column} >= :time_start")
        where_parts.append(f"{metric.time_column} <= :time_end")
        params["time_start"] = time_start.isoformat()
        params["time_end"] = time_end.isoformat()

    sql = f"SELECT {', '.join(select_parts)} FROM {metric.from_sql}"
    if where_parts:
        sql += " WHERE " + " AND ".join(where_parts)
    if intent.dimensions:
        sql += " GROUP BY " + ", ".join(str(i + 1) for i in range(len(intent.dimensions)))
        time_index = next(
            (
                index + 1
                for index, dimension in enumerate(intent.dimensions)
                if (metric.dimensions or {}).get(dimension, {}).get("type") == "time"
            ),
            None,
        )
        if time_index:
            sql += f" ORDER BY {time_index} ASC"
        else:
            sql += f" ORDER BY {metric.key} DESC"
    if intent.limit:
        sql += f" LIMIT {int(intent.limit)}"

    return Plan(
        sql=sql,
        params=params,
        dimensions=list(intent.dimensions),
        labels=labels,
        time_start=time_start,
        time_end=time_end,
        filters_applied=filters_applied,
    )
