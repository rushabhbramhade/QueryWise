"""Source metadata reconciliation tests.

Stored capabilities and column flags are a cache of what the connector reported. When the
connector gains a capability, or the source schema changes, that cache has to move with it or
the action engine refuses work it could safely do.
"""

from __future__ import annotations

import asyncio

from app.capabilities import reconcile_source_capabilities
from app.connectors.base import ConnectorCapabilities
from app.db import SessionLocal
from app.models import DataObject, DataSource
from app.seed import sync_discovered_objects


def _capabilities(*operations: str) -> ConnectorCapabilities:
    return ConnectorCapabilities(
        connector_type="sqlite",
        connector_version="1.0",
        dialect="sqlite",
        connection_modes=["live_query"],
        capabilities=["schema_query", *operations],
        supported_object_types=["table"],
        freshness_semantics="live",
    )


def test_write_capabilities_follow_the_operation_list():
    assert _capabilities("insert", "update", "delete").as_dict()["write_capabilities"] == [
        "create",
        "update",
        "delete",
    ]
    assert _capabilities().as_dict()["write_capabilities"] == []


def test_partial_write_support_is_reported_as_such():
    assert _capabilities("insert").as_dict()["write_capabilities"] == ["create"]


def test_reconcile_restores_missing_capabilities(client):
    """A source stored before writes existed must gain them without being reconnected."""
    db = SessionLocal()
    try:
        source = db.query(DataSource).filter(DataSource.status == "connected").first()
        original = dict(source.capabilities)
        source.capabilities = {key: value for key, value in original.items() if key != "write_capabilities"}
        db.commit()

        asyncio.run(reconcile_source_capabilities())

        db.expire_all()
        stored = db.get(DataSource, source.id)
        assert stored.capabilities["write_capabilities"] == ["create", "update", "delete"]
        assert "insert" in stored.capabilities["capabilities"]
    finally:
        db.rollback()
        db.close()


def test_sync_objects_picks_up_nullability_and_defaults(client):
    """A column that gained a database default must stop being demanded at write time."""
    db = SessionLocal()
    try:
        source = db.query(DataSource).filter(DataSource.status == "connected").first()
        customer = (
            db.query(DataObject)
            .filter(DataObject.source_id == source.id, DataObject.name == "customers")
            .one()
        )
        created_at = next(column for column in customer.columns if column.name == "created_at")
        created_at.has_default = False
        created_at.nullable = False
        db.commit()

        from app.connectors.registry import build_connector

        connector = build_connector(source)
        discovered = asyncio.run(connector.discover_objects())
        diff = sync_discovered_objects(db, source, discovered)
        db.commit()

        db.expire_all()
        refreshed = (
            db.query(DataObject)
            .filter(DataObject.source_id == source.id, DataObject.name == "customers")
            .one()
        )
        column = next(item for item in refreshed.columns if item.name == "created_at")
        assert column.has_default is True
        assert "customers" in diff["changed"]
        assert diff["added"] == []
    finally:
        db.rollback()
        db.close()
