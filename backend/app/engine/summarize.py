from __future__ import annotations

from datetime import datetime
from typing import Any

from ..connectors.base import QueryResultData
from ..models import DataSource, MetricDefinition
from ..schemas import Intent

CURRENCY_SYMBOL = "£"


def format_value(value: Any, unit: str) -> str:
    if value is None:
        return "no value"
    if unit == "currency":
        try:
            return f"{CURRENCY_SYMBOL}{float(value):,.2f}"
        except (TypeError, ValueError):
            return str(value)
    if unit == "number":
        try:
            return f"{float(value):,.0f}"
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def freshness_label(source: DataSource) -> str:
    if source.freshness_mode == "live":
        return "Live — queried at request time"
    if source.freshness_mode == "uploaded_snapshot":
        stamp = source.freshness_watermark.isoformat() if source.freshness_watermark else "unknown"
        return f"Uploaded snapshot — data as of {stamp}"
    if source.freshness_mode == "synced":
        stamp = source.freshness_watermark.isoformat() if source.freshness_watermark else "unknown"
        return f"Synchronized — last successful sync {stamp}"
    return "Freshness unknown"


def describe_period(intent: Intent) -> str:
    label = (intent.time_range.label or "the selected period").lower()
    if label.startswith("last "):
        return f"the {label}"
    return label


def _plural(label: str, count: int) -> str:
    lowered = label.lower()
    if count <= 1:
        return lowered
    if lowered.endswith("y"):
        return f"{lowered[:-1]}ies"
    if lowered.endswith("s"):
        return lowered
    return f"{lowered}s"


def validate_result(
    metric: MetricDefinition, result: QueryResultData, intent: Intent
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    """Check shape and type expectations. Execution success is not evidence of correctness."""
    checks: list[dict[str, Any]] = []
    limitations: list[str] = []

    columns_ok = len(result.columns) == len(intent.dimensions) + 1
    checks.append(
        {
            "name": "result_shape",
            "passed": columns_ok,
            "detail": (
                f"Returned {len(result.columns)} columns for {len(intent.dimensions)} dimension(s) plus the metric."
            ),
        }
    )

    types_ok = True
    if metric.unit in {"currency", "number"}:
        values = [row.get(metric.key) for row in result.rows]
        types_ok = all(value is None or isinstance(value, (int, float)) for value in values)
    checks.append(
        {
            "name": "metric_value_types",
            "passed": types_ok,
            "detail": "Metric values are numeric as expected."
            if types_ok
            else "Metric values contained non-numeric data.",
        }
    )

    if result.truncated:
        limitations.append(
            f"The query returned more than the {len(result.rows)} rows shown. "
            "This view is limited and not the full result set."
        )
    if not result.rows:
        limitations.append(
            "No matching records were found under these filters. "
            "This does not prove that no such records exist outside them."
        )

    checks.append(
        {
            "name": "truncation_labeled",
            "passed": True,
            "detail": "Truncated" if result.truncated else "Complete within the row cap.",
        }
    )
    return (columns_ok and types_ok, checks, limitations)


def _format_dimension_value(dimension: str, value: Any) -> str:
    text = str(value)
    if dimension == "month" and len(text) == 7 and text[4] == "-":
        try:
            return datetime.strptime(text, "%Y-%m").strftime("%B %Y")
        except ValueError:
            return text
    return text


def summarize(
    metric: MetricDefinition,
    intent: Intent,
    result: QueryResultData,
    source: DataSource,
    limitations: list[str],
) -> str:
    period = describe_period(intent)
    metric_name = metric.business_name.lower()
    filters = intent.filters or {}
    filter_text = ""
    if filters:
        filter_text = " for " + ", ".join(f"{key}: {value}" for key, value in filters.items())

    if not result.rows:
        return (
            f"No matching records were found for {metric_name}{filter_text} in {period}. "
            "That reflects these filters and this source only; it does not prove that no such records exist."
        )

    if intent.dimensions:
        labels = [metric.dimensions[dim].get("label", dim) for dim in intent.dimensions]
        time_dimensions = [dim for dim in intent.dimensions if metric.dimensions[dim].get("type") == "time"]
        if time_dimensions:
            peak = max(
                result.rows,
                key=lambda row: row.get(metric.key) if isinstance(row.get(metric.key), (int, float)) else float("-inf"),
            )
            peak_label = " / ".join(_format_dimension_value(dim, peak.get(dim)) for dim in intent.dimensions)
            peak_value = format_value(peak.get(metric.key), metric.unit)
            grouping = " and ".join(_plural(label, len(result.rows)) for label in labels)
            return (
                f"{metric.business_name} by {grouping}{filter_text} in {period}: "
                f"{len(result.rows)} data points returned. {peak_label} was the highest at {peak_value}. "
                f"Based on {source.name} using the approved {metric.business_name} v{metric.version} definition."
            )
        grouping = " and ".join(_plural(label, len(result.rows)) for label in labels)
        top_row = result.rows[0]
        top_label = " / ".join(_format_dimension_value(dim, top_row.get(dim)) for dim in intent.dimensions)
        top_value = format_value(top_row.get(metric.key), metric.unit)
        prefix = (
            f"Here are the top {len(result.rows)} {grouping} by {metric_name}{filter_text} in {period}. "
            if len(result.rows) > 1
            else f"Here is the {grouping} result for {metric_name}{filter_text} in {period}. "
        )
        return (
            f"{prefix}{top_label} leads with {top_value}. "
            f"Based on {source.name} using the approved {metric.business_name} v{metric.version} definition."
        )

    value = result.rows[0].get(metric.key)
    verb = "was" if "average" in metric.key else "totalled"
    return (
        f"{metric.business_name} {verb} {format_value(value, metric.unit)}{filter_text} in {period}. "
        f"Based on {source.name} using the approved {metric.business_name} v{metric.version} definition."
    )


def limitations_for(
    metric: MetricDefinition,
    source: DataSource,
    extra: list[str],
) -> list[str]:
    limitations = list(extra)
    if metric.notes:
        limitations.append(metric.notes)
    if source.freshness_mode != "live":
        limitations.append("This answer uses stored data, not a live query. Freshness is shown with the result.")
    return limitations


def executed_at_label(value: datetime | None) -> str:
    return value.isoformat() if value else "unknown"
