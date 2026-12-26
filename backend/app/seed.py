from __future__ import annotations

import asyncio
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .connectors.sqlite_source import SQLiteConnector
from .demo_data import build_demo_database
from .models import (
    ColumnMetadata,
    DataObject,
    DataSource,
    GlossaryTerm,
    MetricDefinition,
    Relationship,
    Tenant,
    User,
)
from .security import hash_password

DEMO_PASSWORD = "demo-password"

SHARED_DIMENSIONS = {
    "customer": {"label": "Customer", "sql": "c.name", "type": "text"},
    "country": {"label": "Country", "sql": "c.country", "type": "text"},
    "segment": {"label": "Customer segment", "sql": "c.segment", "type": "text"},
    "channel": {"label": "Channel", "sql": "s.channel", "type": "text"},
    "month": {"label": "Month", "sql": "strftime('%Y-%m', s.ordered_at)", "type": "time"},
    "day": {"label": "Day", "sql": "date(s.ordered_at)", "type": "time"},
}
SALES_FROM = "order_revenue s JOIN customers c ON c.id = s.customer_id"
SALES_STATUS_VALUES = ["completed", "cancelled", "refunded", "pending"]

METRICS: list[dict] = [
    {
        "key": "net_revenue",
        "business_name": "Net revenue",
        "synonyms": ["net revenue", "revenue", "sales", "net sales", "turnover"],
        "description": (
            "Completed order value (quantity × unit price − discount) less refunds. "
            "Cancelled and pending orders are excluded."
        ),
        "from_sql": SALES_FROM,
        "expression": "SUM(s.gross_amount - s.refund_amount)",
        "time_column": "s.ordered_at",
        "status_column": "s.status",
        "grain": "order",
        "dimensions": SHARED_DIMENSIONS,
        "default_filters": ["s.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "currency",
        "owner": "Finance Analytics",
        "notes": "Tax and shipping are excluded because the source does not store them separately.",
    },
    {
        "key": "gross_sales",
        "business_name": "Gross sales",
        "synonyms": ["gross sales", "gross revenue", "total sales", "booked sales", "sales", "revenue"],
        "description": "Completed order value before refunds, including discounts already applied.",
        "from_sql": SALES_FROM,
        "expression": "SUM(s.gross_amount)",
        "time_column": "s.ordered_at",
        "status_column": "s.status",
        "grain": "order",
        "dimensions": SHARED_DIMENSIONS,
        "default_filters": ["s.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "currency",
        "owner": "Finance Analytics",
        "notes": "Refunds are not deducted in this metric.",
    },
    {
        "key": "order_count",
        "business_name": "Order count",
        "synonyms": ["order count", "how many orders", "number of orders", "orders", "order volume"],
        "description": "Distinct completed orders.",
        "from_sql": SALES_FROM,
        "expression": "COUNT(DISTINCT s.order_id)",
        "time_column": "s.ordered_at",
        "status_column": "s.status",
        "grain": "order",
        "dimensions": SHARED_DIMENSIONS,
        "default_filters": ["s.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "number",
        "owner": "Operations",
        "notes": None,
    },
    {
        "key": "average_order_value",
        "business_name": "Average order value",
        "synonyms": ["average order value", "aov", "average basket", "average order size"],
        "description": "Gross order value divided by distinct completed orders.",
        "from_sql": SALES_FROM,
        "expression": "ROUND(SUM(s.gross_amount) / NULLIF(COUNT(DISTINCT s.order_id), 0), 2)",
        "time_column": "s.ordered_at",
        "status_column": "s.status",
        "grain": "order",
        "dimensions": SHARED_DIMENSIONS,
        "default_filters": ["s.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "currency",
        "owner": "Finance Analytics",
        "notes": "Uses gross value so it can be compared with basket size reporting.",
    },
    {
        "key": "active_customers",
        "business_name": "Active customers",
        "synonyms": ["active customers", "active customer", "active buyers"],
        "description": "Distinct customers with at least one completed order in the chosen window.",
        "from_sql": SALES_FROM,
        "expression": "COUNT(DISTINCT s.customer_id)",
        "time_column": "s.ordered_at",
        "status_column": "s.status",
        "grain": "customer",
        "dimensions": {
            "country": SHARED_DIMENSIONS["country"],
            "segment": SHARED_DIMENSIONS["segment"],
            "channel": SHARED_DIMENSIONS["channel"],
        },
        "default_filters": ["s.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "parameters": {
            "window_days": {
                "label": "Active window",
                "question": "Which activity window should count as an active customer?",
                "reason": "The approved definition needs a window, and 30, 60 and 90 days give different totals.",
                "options": [
                    {
                        "id": "30",
                        "label": "Last 30 days",
                        "description": "Customers with a completed order in the last 30 days.",
                        "value": {"window_days": 30},
                    },
                    {
                        "id": "60",
                        "label": "Last 60 days",
                        "description": "Customers with a completed order in the last 60 days.",
                        "value": {"window_days": 60},
                    },
                    {
                        "id": "90",
                        "label": "Last 90 days",
                        "description": "Customers with a completed order in the last 90 days.",
                        "value": {"window_days": 90},
                    },
                ],
            }
        },
        "unit": "number",
        "owner": "Growth Analytics",
        "notes": "The workspace has no default window on purpose: the choice materially changes the answer.",
    },
    {
        "key": "units_sold",
        "business_name": "Units sold",
        "synonyms": ["units sold", "units", "quantity sold", "items sold", "volume"],
        "description": "Total product units in completed orders.",
        "from_sql": ("order_items oi JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id"),
        "expression": "SUM(oi.quantity)",
        "time_column": "o.ordered_at",
        "status_column": "o.status",
        "grain": "order_item",
        "dimensions": {
            "product": {"label": "Product", "sql": "p.name", "type": "text"},
            "category": {"label": "Category", "sql": "p.category", "type": "text"},
            "channel": {"label": "Channel", "sql": "o.channel", "type": "text"},
            "month": {"label": "Month", "sql": "strftime('%Y-%m', o.ordered_at)", "type": "time"},
            "day": {"label": "Day", "sql": "date(o.ordered_at)", "type": "time"},
        },
        "default_filters": ["o.status = 'completed'"],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "number",
        "owner": "Merchandising",
        "notes": None,
    },
    {
        "key": "refund_amount",
        "business_name": "Refund amount",
        "synonyms": ["refund amount", "refunds", "refunded amount", "money refunded"],
        "description": "Total value refunded, using the refund event date.",
        "from_sql": "refunds r JOIN orders o ON o.id = r.order_id",
        "expression": "SUM(r.amount)",
        "time_column": "r.refunded_at",
        "status_column": "o.status",
        "grain": "refund",
        "dimensions": {
            "month": {"label": "Month", "sql": "strftime('%Y-%m', r.refunded_at)", "type": "time"},
            "channel": {"label": "Channel", "sql": "o.channel", "type": "text"},
        },
        "default_filters": [],
        "filter_values": {"status": SALES_STATUS_VALUES},
        "unit": "currency",
        "owner": "Finance Analytics",
        "notes": "Refund dates can fall outside the order date range.",
    },
]

GLOSSARY: list[dict] = [
    {
        "term": "Net revenue",
        "synonyms": ["revenue after refunds", "net sales"],
        "description": "Completed order value less refunds, before tax and shipping.",
        "metric_key": "net_revenue",
        "owner": "Finance Analytics",
    },
    {
        "term": "Gross sales",
        "synonyms": ["booked sales", "gross revenue"],
        "description": "Completed order value before refunds.",
        "metric_key": "gross_sales",
        "owner": "Finance Analytics",
    },
    {
        "term": "Active customer",
        "synonyms": ["active buyer"],
        "description": "A customer with at least one completed order inside the agreed activity window.",
        "metric_key": "active_customers",
        "owner": "Growth Analytics",
    },
    {
        "term": "AOV",
        "synonyms": ["average order value", "basket size"],
        "description": "Gross order value divided by completed orders.",
        "metric_key": "average_order_value",
        "owner": "Finance Analytics",
    },
    {
        "term": "Completed order",
        "synonyms": ["paid order"],
        "description": (
            "An order with status 'completed'. Cancelled and pending orders are excluded from revenue metrics."
        ),
        "metric_key": None,
        "owner": "Operations",
    },
]

STARTER_QUESTIONS = [
    "What was net revenue in the last 90 days?",
    "Which 5 products sold the most units last month?",
    "How many orders were cancelled last quarter?",
    "Which countries generated the most net revenue this quarter?",
    "How many active customers did we have in the last 30 days?",
    "Show monthly net revenue for the last 6 months",
    "Which database are you using?",
    "What metrics can I ask about?",
]


def _run_async(coro):
    """Run a connector coroutine from synchronous code, even inside an event loop."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def seed_workspace(db: Session) -> None:
    settings = get_settings()
    build_demo_database(settings.demo_source_path)

    if db.execute(select(Tenant).where(Tenant.slug == "acme")).scalar_one_or_none():
        return

    acme = Tenant(name="Acme Commerce", slug="acme")
    globex = Tenant(name="Globex Retail", slug="globex")
    db.add_all([acme, globex])
    db.flush()

    users = [
        (acme, "Ada Okafor", "ada@acme.test", "owner"),
        (acme, "Milo Lindqvist", "milo@acme.test", "analyst"),
        (acme, "Bea Moreau", "bea@acme.test", "business_user"),
        (acme, "Ravi Shah", "ravi@acme.test", "admin"),
        (globex, "Gary Novak", "gary@globex.test", "owner"),
    ]
    for tenant, name, email, role in users:
        db.add(
            User(
                tenant_id=tenant.id,
                name=name,
                email=email,
                role=role,
                password_hash=hash_password(DEMO_PASSWORD),
            )
        )
    db.flush()

    for tenant in (acme, globex):
        provision_demo_source(db, tenant)

    db.commit()


def demo_source_path(tenant: Tenant) -> Path:
    """Each workspace gets its own copy of the demo database, so sandbox edits stay isolated."""
    settings = get_settings()
    return settings.demo_source_path.parent / f"commerce-{tenant.slug}.db"


def provision_demo_source(db: Session, tenant: Tenant, name: str = "Commerce database") -> DataSource:
    """Create a demo commerce source with discovered objects and the approved metric set."""
    settings = get_settings()
    path = demo_source_path(tenant)
    if not path.exists():
        build_demo_database(settings.demo_source_path)
        shutil.copyfile(settings.demo_source_path, path)
    source = DataSource(
        tenant_id=tenant.id,
        name=name,
        connector_type="demo_commerce",
        connection_mode="live_query",
        status="connected",
        dialect="sqlite",
        config={"path": str(path), "allow_writes": True, "sandbox": True},
        capabilities={
            "connector_type": "sqlite",
            "connector_version": "1.0",
            "dialect": "sqlite",
            "connection_modes": ["live_query"],
            "capabilities": [
                "schema_discovery",
                "sql_query",
                "relationships",
                "cancel_query",
                "insert",
                "update",
                "delete",
            ],
            "write_capabilities": ["create", "update", "delete"],
            "supported_object_types": ["table", "view"],
            "freshness_semantics": "live",
        },
        last_tested_at=datetime.now(UTC),
        last_schema_refresh_at=datetime.now(UTC),
        freshness_mode="live",
        freshness_watermark=datetime.now(UTC),
        schema_version=1,
    )
    db.add(source)
    db.flush()

    connector = SQLiteConnector(path, connection_mode="live_query")
    discovered = _run_async(connector.discover_objects())
    allowed_objects = {"order_revenue", "customers", "orders", "order_items", "products", "refunds"}

    for obj in discovered:
        data_object = DataObject(
            tenant_id=tenant.id,
            source_id=source.id,
            schema_name=obj.schema_name,
            name=obj.name,
            kind=obj.kind,
            row_estimate=obj.row_estimate,
            description=_describe(obj.name),
            is_allowed=obj.name in allowed_objects,
        )
        db.add(data_object)
        db.flush()
        for column in obj.columns:
            db.add(
                ColumnMetadata(
                    tenant_id=tenant.id,
                    object_id=data_object.id,
                    name=column.name,
                    data_type=column.data_type,
                    nullable=column.nullable,
                    is_primary_key=column.is_primary_key,
                    has_default=column.has_default,
                    sensitivity=column.sensitivity,
                    is_excluded=column.name == "email",
                    description=None,
                )
            )

    db.flush()
    for relationship in _run_async(connector.get_relationships()):
        db.add(
            Relationship(
                tenant_id=tenant.id,
                source_id=source.id,
                left_object=relationship["left_object"],
                left_column=relationship["left_column"],
                right_object=relationship["right_object"],
                right_column=relationship["right_column"],
                cardinality=relationship["cardinality"],
                origin=relationship["origin"],
                approval_status="approved",
            )
        )
    db.add(
        Relationship(
            tenant_id=tenant.id,
            source_id=source.id,
            left_object="order_revenue",
            left_column="customer_id",
            right_object="customers",
            right_column="id",
            cardinality="many_to_one",
            origin="inferred",
            confidence=0.94,
            approval_status="pending",
        )
    )

    for definition in METRICS:
        db.add(
            MetricDefinition(
                tenant_id=tenant.id,
                source_id=source.id,
                dialect="sqlite",
                status="approved",
                version=1,
                effective_from=datetime.now(UTC),
                **definition,
            )
        )
    if not db.execute(select(GlossaryTerm).where(GlossaryTerm.tenant_id == tenant.id)).first():
        for term in GLOSSARY:
            db.add(GlossaryTerm(tenant_id=tenant.id, status="approved", version=1, **term))
    return source


def _describe(name: str) -> str:
    return {
        "customers": "One row per customer account.",
        "products": "Catalogue of sellable products.",
        "orders": "Order header with status, channel and order date.",
        "order_items": "Line items with quantity, price and discount.",
        "refunds": "Refund events linked to orders.",
        "order_revenue": "Approved view: order value and refunds aggregated per order.",
        "staff": "Internal staff records. Not approved for analytical access.",
    }.get(name, "")


def starter_questions(db: Session, tenant_id: str) -> list[str]:
    approved = (
        db.execute(
            select(MetricDefinition.key).where(
                MetricDefinition.tenant_id == tenant_id, MetricDefinition.status == "approved"
            )
        )
        .scalars()
        .all()
    )
    return STARTER_QUESTIONS if approved else []


if __name__ == "__main__":  # pragma: no cover - CLI helper
    from .db import init_db, session_scope

    init_db()
    with session_scope() as session:
        seed_workspace(session)
    print("Seeded demo workspace. Sign in as ada@acme.test / demo-password")


def sync_discovered_objects(db: Session, source: DataSource, discovered) -> dict[str, list[str]]:
    """Bring stored objects and columns in line with a fresh discovery.

    Nullability and column defaults change when the source schema changes, and a stale copy
    makes the action engine demand values the database fills itself. Returns what changed so a
    job can report it.
    """
    existing = {
        obj.name: obj
        for obj in db.execute(select(DataObject).where(DataObject.source_id == source.id)).scalars()
    }
    added: list[str] = []
    changed: list[str] = []
    for info in discovered:
        current = existing.get(info.name)
        if current is None:
            added.append(info.name)
            data_object = DataObject(
                tenant_id=source.tenant_id,
                source_id=source.id,
                schema_name=info.schema_name,
                name=info.name,
                kind=info.kind,
                row_estimate=info.row_estimate,
                is_allowed=False,
            )
            db.add(data_object)
            db.flush()
            for column in info.columns:
                db.add(
                    ColumnMetadata(
                        tenant_id=source.tenant_id,
                        object_id=data_object.id,
                        name=column.name,
                        data_type=column.data_type,
                        nullable=column.nullable,
                        is_primary_key=column.is_primary_key,
                        has_default=column.has_default,
                        sensitivity=column.sensitivity,
                        is_excluded=column.name == "email",
                    )
                )
            continue

        current.row_estimate = info.row_estimate
        columns = {column.name: column for column in current.columns}
        incoming = {column.name for column in info.columns}
        if set(columns) != incoming:
            changed.append(info.name)
        for column in info.columns:
            stored = columns.get(column.name)
            if stored is None:
                continue
            if (
                stored.data_type != column.data_type
                or stored.nullable != column.nullable
                or stored.has_default != column.has_default
                or stored.is_primary_key != column.is_primary_key
            ):
                if info.name not in changed:
                    changed.append(info.name)
                stored.data_type = column.data_type
                stored.nullable = column.nullable
                stored.has_default = column.has_default
                stored.is_primary_key = column.is_primary_key
    removed = [name for name in existing if name not in {info.name for info in discovered}]
    db.flush()
    return {"added": added, "changed": changed, "removed": removed}
