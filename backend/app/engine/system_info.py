"""Answers application and workspace questions from live configuration.

These answers are produced without planning or executing SQL. Nothing here reads the
source database, and nothing may include a DSN, host, credential or secret reference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import DataObject, DataSource, MetricDefinition, Relationship, User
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


def _object_detail(db: Session, tenant_id: str, source: DataSource, name: str) -> SystemInfoOut:
    """Describe one approved object: its columns, keys and approved relationships."""
    obj = (
        db.execute(
            select(DataObject).where(
                DataObject.tenant_id == tenant_id,
                DataObject.source_id == source.id,
                func.lower(DataObject.name) == name.lower(),
            )
        )
        .scalars()
        .first()
    )
    if obj is None:
        return SystemInfoOut(
            kind="table_schema",
            title=f"{name} is not in the approved scope",
            facts=[SystemFact(label="Data source", value=source.name)],
            items=["Ask an administrator to approve the table in Data sources if you need it."],
            items_label="Next step",
        )

    columns = [column for column in obj.columns if not column.is_excluded]
    hidden = len(obj.columns) - len(columns)
    items = []
    for column in columns:
        marker = " · primary key" if column.is_primary_key else ""
        items.append(f"{column.name} — {column.data_type}{marker}")

    relationships = db.execute(
        select(Relationship).where(
            Relationship.tenant_id == tenant_id,
            Relationship.source_id == source.id,
            Relationship.approval_status == "approved",
            or_(
                func.lower(Relationship.left_object) == obj.name.lower(),
                func.lower(Relationship.right_object) == obj.name.lower(),
            ),
        )
    ).scalars().all()
    related = [
        f"{rel.left_object}.{rel.left_column} → {rel.right_object}.{rel.right_column} "
        f"({rel.cardinality.replace('_', ' ')})"
        for rel in relationships
    ]

    facts = [
        SystemFact(label="Table", value=obj.name),
        SystemFact(label="Type", value=obj.kind),
        SystemFact(
            label="Rows (estimate)",
            value=f"{obj.row_estimate:,}" if obj.row_estimate is not None else "unknown",
        ),
        SystemFact(label="Columns", value=str(len(columns))),
    ]
    if obj.description:
        facts.append(SystemFact(label="Purpose", value=obj.description))
    if hidden:
        facts.append(SystemFact(label="Excluded columns", value=f"{hidden} hidden from answers"))
    return SystemInfoOut(
        kind="table_schema",
        title=f"{obj.name} has {len(columns)} readable columns.",
        facts=facts,
        items=items + ([f"Relationship: {line}" for line in related] if related else []),
        items_label="Columns and relationships",
    )


def _schema_overview(db: Session, tenant_id: str, source: DataSource) -> SystemInfoOut:
    objects = (
        db.execute(
            select(DataObject).where(
                DataObject.tenant_id == tenant_id,
                DataObject.source_id == source.id,
                DataObject.is_allowed.is_(True),
            )
            .order_by(DataObject.name)
        )
        .scalars()
        .all()
    )
    relationships = db.execute(
        select(Relationship).where(
            Relationship.tenant_id == tenant_id,
            Relationship.source_id == source.id,
            Relationship.approval_status == "approved",
        )
    ).scalars().all()
    items = [
        f"{obj.name} — {len([column for column in obj.columns if not column.is_excluded])} columns, "
        f"{obj.row_estimate:,} rows" if obj.row_estimate is not None
        else f"{obj.name} — {len([column for column in obj.columns if not column.is_excluded])} columns"
        for obj in objects
    ]
    return SystemInfoOut(
        kind="schema_overview",
        title=f"{source.name} exposes {len(objects)} approved tables and {len(relationships)} approved relationships.",
        facts=[
            SystemFact(label="Data source", value=f"{source.name} ({_source_label(source)})"),
            SystemFact(label="Schema version", value=str(source.schema_version)),
            SystemFact(label="Approved relationships", value=str(len(relationships))),
        ],
        items=items,
        items_label="Tables",
    )


def _relationships_answer(db: Session, tenant_id: str, source: DataSource) -> SystemInfoOut:
    relationships = db.execute(
        select(Relationship).where(
            Relationship.tenant_id == tenant_id,
            Relationship.source_id == source.id,
            Relationship.approval_status == "approved",
        )
    ).scalars().all()
    if not relationships:
        return SystemInfoOut(
            kind="relationships_information",
            title="No approved relationships are declared for this source.",
            items=[
                "Join questions need a declared relationship between two approved tables.",
                "An administrator can add one in the semantic catalog.",
            ],
            items_label="Next step",
        )
    return SystemInfoOut(
        kind="relationships_information",
        title=f"{len(relationships)} relationships are approved for joins in {source.name}.",
        items=[
            f"{rel.left_object}.{rel.left_column} → {rel.right_object}.{rel.right_column} "
            f"({rel.cardinality.replace('_', ' ')}, {rel.origin})"
            for rel in relationships
        ],
        items_label="Approved relationships",
    )


def build_answer(db: Session, tenant_id: str, kind: str, object_name: str | None = None) -> SystemInfoOut:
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
            SystemFact(
                label="Connected sources",
                value=f"{sum(1 for s in sources if s.status == 'connected')} of {len(sources)}",
            ),
        ]
        for source in sources:
            facts.append(
                SystemFact(
                    label=source.name,
                    value=(
                        f"{source.status.replace('_', ' ')} · {_source_label(source)} "
                        f"· tested {_relative(source.last_tested_at)}"
                    ),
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

    if kind == "table_schema":
        if active is None:
            return SystemInfoOut(
                kind=kind,
                title="No data source is connected",
                facts=[SystemFact(label="Data source", value="none connected")],
            )
        if not object_name:
            return _schema_overview(db, tenant_id, active)
        return _object_detail(db, tenant_id, active, object_name)

    if kind == "schema_overview":
        if active is None:
            return SystemInfoOut(
                kind=kind,
                title="No data source is connected",
                facts=[SystemFact(label="Data source", value="none connected")],
            )
        return _schema_overview(db, tenant_id, active)

    if kind == "relationships_information":
        if active is None:
            return SystemInfoOut(
                kind=kind,
                title="No data source is connected",
                facts=[SystemFact(label="Data source", value="none connected")],
            )
        return _relationships_answer(db, tenant_id, active)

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
        "Show records, filters, counts and sums over approved tables",
        "Join tables only through approved relationships",
        "Ask one clarifying question when a measure, table or definition is ambiguous",
        "Show the definition, filters, freshness and policy checks behind each answer",
        "Change single records through a preview and explicit confirmation, with an audit trail",
        "Explain the workspace, the schema and how to use each feature",
        "Refuse out-of-scope and unsupported requests instead of guessing",
    ]
    facts = [
        SystemFact(label="Reads", value="bounded, parameterized, row-capped"),
        SystemFact(label="Writes", value="single record, preview + confirmation, audited"),
        SystemFact(label="Row cap", value=f"{settings.max_rows} rows per query"),
        SystemFact(label="Statement timeout", value=f"{settings.statement_timeout_ms} ms"),
        SystemFact(label="Interpretation", value="approved metrics and tables, no free-form SQL"),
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
