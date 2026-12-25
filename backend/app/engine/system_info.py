"""Answers application and workspace questions from live configuration.

These answers are produced without planning or executing SQL. Nothing here reads the
source database, and nothing may include a DSN, host, credential or secret reference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import DataObject, DataSource, MetricDefinition, User
from ..schemas import SystemFact, SystemInfoOut

# Friendly names for connector types. Unknown connectors fall back to the dialect so a new
# connector is described correctly without a code change.
CONNECTOR_LABELS: dict[str, str] = {
    "demo_commerce": "SQLite",
    "sqlite": "SQLite",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
}


@dataclass
class SystemQuestion:
    kind: str
    matched: list[str] = field(default_factory=list)


def _source_label(source: DataSource) -> str:
    return CONNECTOR_LABELS.get(source.connector_type.lower(), source.dialect.title())


def _approved_metrics(db: Session, tenant_id: str, source_id: str | None) -> list[MetricDefinition]:
    query = select(MetricDefinition).where(MetricDefinition.tenant_id == tenant_id)
    if source_id:
        query = query.where(MetricDefinition.source_id == source_id)
    return db.execute(query.order_by(MetricDefinition.business_name)).scalars().all()


def _objects_in_scope(db: Session, tenant_id: str, source_id: str) -> list[str]:
    return list(
        db.execute(
            select(DataObject.name)
            .where(
                DataObject.tenant_id == tenant_id,
                DataObject.source_id == source_id,
                DataObject.is_allowed.is_(True),
            )
            .order_by(DataObject.name)
        )
        .scalars()
        .all()
    )


def _relative(moment: datetime | None) -> str:
    if moment is None:
        return "never"
    delta = datetime.now(UTC) - moment.astimezone(UTC)
    seconds = int(delta.total_seconds())
    if seconds < 90:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hr ago"
    return f"{hours // 24} days ago"


def build_answer(db: Session, tenant_id: str, kind: str) -> SystemInfoOut:
    """Render one system-information answer for a tenant. Callers own authorization."""
    settings = get_settings()
    sources = (
        db.execute(select(DataSource).where(DataSource.tenant_id == tenant_id).order_by(DataSource.created_at))
        .scalars()
        .all()
    )
    active = next((source for source in sources if source.status == "connected"), None)
    metrics = _approved_metrics(db, tenant_id, active.id if active else None)
    metric_names = [metric.business_name for metric in metrics]

    if kind == "connection_status":
        if not sources:
            return SystemInfoOut(
                kind=kind,
                title="No data source configured",
                facts=[
                    SystemFact(label="Connected sources", value="0"),
                    SystemFact(label="Workspace", value="ready, awaiting a source"),
                ],
            )
        facts = [
            SystemFact(label="Connected sources", value=f"{sum(1 for s in sources if s.status == 'connected')} of {len(sources)}"),
        ]
        for source in sources:
            facts.append(
                SystemFact(
                    label=source.name,
                    value=f"{source.status.replace('_', ' ')} · {_source_label(source)} · tested {_relative(source.last_tested_at)}",
                )
            )
        status = active.status if active else sources[0].status
        title = (
            "Your data source is connected." if status == "connected" else "Your data source needs attention."
        )
        return SystemInfoOut(kind=kind, title=title, facts=facts)

    if kind == "database_information":
        if active is None:
            return SystemInfoOut(
                kind=kind,
                title="No active data source",
                facts=[SystemFact(label="Data source", value="none connected")],
                items=[
                    "Questions about business metrics cannot run until an administrator connects a source.",
                    "Ask an administrator to connect and scope a source in Data sources.",
                ],
                items_label="What this means",
            )
        return SystemInfoOut(
            kind=kind,
            title=f"You are currently using {_source_label(active)} as your connected data source.",
            facts=[
                SystemFact(label="Source", value=active.name),
                SystemFact(label="Database", value=_source_label(active)),
                SystemFact(label="Access", value=f"{active.connection_mode.replace('_', ' ')} (read-only)"),
                SystemFact(label="Freshness", value=active.freshness_mode.replace("_", " ")),
                SystemFact(label="Approved tables", value=str(len(_objects_in_scope(db, tenant_id, active.id)))),
                SystemFact(label="Last tested", value=_relative(active.last_tested_at)),
            ],
        )

    if kind == "tables_information":
        if active is None:
            return SystemInfoOut(
                kind=kind,
                title="No tables are available yet",
                facts=[SystemFact(label="Data source", value="none connected")],
            )
        objects = _objects_in_scope(db, tenant_id, active.id)
        return SystemInfoOut(
            kind=kind,
            title=f"{len(objects)} tables are approved for questions in {active.name}.",
            facts=[SystemFact(label="Data source", value=f"{active.name} ({_source_label(active)})")],
            items=objects,
            items_label="Approved tables",
        )

    if kind == "metrics_information":
        if not metric_names:
            return SystemInfoOut(
                kind=kind,
                title="No metrics are approved yet",
                items=["An administrator needs to approve metric definitions in the semantic catalog."],
                items_label="Next step",
            )
        return SystemInfoOut(
            kind=kind,
            title=f"{len(metric_names)} approved metrics are available in this workspace.",
            facts=[
                SystemFact(label="Source", value=active.name if active else "—"),
                SystemFact(label="Schema version", value=str(active.schema_version if active else "—")),
            ],
            items=[f"{metric.business_name} (v{metric.version})" for metric in metrics],
            items_label="Approved metrics",
        )

    if kind == "workspace_information":
        members = db.execute(
            select(func.count()).select_from(User).where(User.tenant_id == tenant_id)
        ).scalar_one()
        return SystemInfoOut(
            kind=kind,
            title="This workspace is isolated to your organization.",
            facts=[
                SystemFact(label="Members", value=str(members)),
                SystemFact(label="Data sources", value=str(len(sources))),
                SystemFact(label="Approved metrics", value=str(len(metrics))),
                SystemFact(label="Query mode", value="read-only, row-capped, audited"),
            ],
        )

    # capabilities
    items = [
        "Answer questions about approved metrics using your connected source",
        "Ask one clarifying question when a measure or definition is ambiguous",
        "Show the metric definition, filters, freshness and policy checks behind each answer",
        "Refuse write, out-of-scope and unsupported requests instead of guessing",
        "Keep questions, answers and access events in an audit trail",
    ]
    facts = [
        SystemFact(label="Read-only", value="yes — data is never changed"),
        SystemFact(label="Row cap", value=f"{settings.max_rows} rows per query"),
        SystemFact(label="Statement timeout", value=f"{settings.statement_timeout_ms} ms"),
        SystemFact(label="Interpretation", value="approved metrics only, no free-form SQL"),
    ]
    if metric_names:
        facts.append(SystemFact(label="Approved metrics", value=str(len(metric_names))))
    return SystemInfoOut(
        kind="capabilities",
        title="QueryWise answers questions about approved business metrics in your connected data.",
        facts=facts,
        items=items,
        items_label="What it can do",
    )
