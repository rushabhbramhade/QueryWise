"""Keep stored source metadata in step with the connector build.

A source records what its connector reported when it was connected. When the product gains a
capability, such as governed writes, an existing source keeps the old list and would refuse
work it can now do safely. Reconciling at startup removes that upgrade trap without asking an
administrator to reconnect every source.
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .connectors.registry import build_connector
from .db import session_scope
from .demo_data import DEMO_DATA_VERSION, build_demo_database, demo_data_version
from .models import DataSource
from .seed import sync_discovered_objects

logger = logging.getLogger("querywise")


async def reconcile_source_capabilities() -> int:
    """Refresh stored capabilities from each connected source's connector.

    Returns the number of sources that changed. A connector that cannot be reached is skipped:
    its source keeps the last known capabilities and the failure is logged without secrets.
    """
    changed = 0
    with session_scope() as db:
        sources = (
            db.execute(select(DataSource).where(DataSource.status == "connected")).scalars().all()
        )
        for source in sources:
            if source.connector_type == "demo_commerce" and await _sync_demo_sandbox(db, source):
                changed += 1
            try:
                capabilities = await build_connector(source).get_capabilities()
            except Exception as exc:
                logger.warning("capability refresh skipped for %s: %s", source.name, type(exc).__name__)
                continue
            payload = capabilities.as_dict()
            if payload != (source.capabilities or {}):
                source.capabilities = payload
                changed += 1
    if changed:
        logger.info("refreshed metadata for %d source(s)", changed)
    return changed


async def _sync_demo_sandbox(db: Session, source: DataSource) -> bool:
    """Keep the demo sandbox and its stored metadata aligned with the current builder.

    The sandbox holds generated data, so it is rebuilt when the generator changed, and its
    stored columns are re-read on every start: a demo that lies about its own schema teaches
    the wrong lesson. Real sources are only touched by an explicit schema refresh.
    """
    config = dict(source.config or {})
    if not config.get("allow_writes"):
        source.config = {**config, "allow_writes": True, "sandbox": True}
        config = source.config
    path = Path(config.get("path") or "")
    if not path.name:
        return False
    rebuilt = False
    if demo_data_version(path) < DEMO_DATA_VERSION:
        build_demo_database(path)
        rebuilt = True
        logger.info("rebuilt demo sandbox for %s", source.name)
    connector = build_connector(source)
    sync_discovered_objects(db, source, await connector.discover_objects())
    if rebuilt:
        source.schema_version += 1
    return True
