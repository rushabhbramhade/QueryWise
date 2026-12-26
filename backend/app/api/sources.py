from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from .. import audit, jobs
from ..config import get_settings
from ..connectors.base import ConnectorError
from ..connectors.registry import build_connector
from ..demo_data import build_demo_database
from ..engine.semantic import load_catalog
from ..models import ColumnMetadata, DataObject, DataSource, Job, MetricDefinition
from ..schemas import (
    ConnectionTestOut,
    JobOut,
    ObjectOut,
    ScopeUpdate,
    SourceCreate,
    SourceOut,
)
from ..secrets import SecretStore
from ..security import Auth, Db
from ..seed import provision_demo_source
from ..serializers import object_out, source_out

router = APIRouter(prefix="/api/v1", tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
def list_sources(auth: Auth, db: Db) -> list[SourceOut]:
    sources = (
        db.execute(select(DataSource).where(DataSource.tenant_id == auth.tenant_id).order_by(DataSource.created_at))
        .scalars()
        .all()
    )
    return [source_out(db, source) for source in sources]


@router.post("/sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
async def create_source(payload: SourceCreate, auth: Auth, db: Db) -> SourceOut:
    auth.require("manage_sources")

    if payload.connector_type == "demo_commerce":
        source = provision_demo_source(db, auth.tenant, name=payload.name)
        audit.record(
            db,
            auth,
            "source.created",
            "source",
            source.id,
            detail={"connector_type": source.connector_type},
        )
        db.commit()
        return source_out(db, source)

    if not payload.host or not payload.database or not payload.username or not payload.password:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INCOMPLETE_CONFIGURATION",
                "message": "Host, database, username and password are required for PostgreSQL.",
            },
        )

    secret_ref = SecretStore.put(payload.password)
    source = DataSource(
        tenant_id=auth.tenant_id,
        name=payload.name,
        connector_type="postgres",
        connection_mode="live_query",
        status="attention",
        dialect="postgres",
        secret_ref=secret_ref,
        config={
            "host": payload.host,
            "port": payload.port or 5432,
            "database": payload.database,
            "username": payload.username,
            "ssl_mode": payload.ssl_mode,
        },
        capabilities={},
        freshness_mode="live",
        created_by=auth.user.id,
    )
    db.add(source)
    db.flush()

    connector = build_connector(source)
    try:
        test = await connector.test_connection()
        if not test.ok:
            raise ConnectorError("AUTH_FAILED", test.message)
        discovered = await connector.discover_objects()
        capabilities = await connector.get_capabilities()
    except ConnectorError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.category, "message": exc.safe_message}) from exc

    source.capabilities = capabilities.as_dict()
    source.status = "connected"
    source.last_tested_at = datetime.now(UTC)
    source.last_schema_refresh_at = datetime.now(UTC)
    source.schema_version = 1
    for obj in discovered:
        data_object = DataObject(
            tenant_id=auth.tenant_id,
            source_id=source.id,
            schema_name=obj.schema_name,
            name=obj.name,
            kind=obj.kind,
            row_estimate=obj.row_estimate,
            is_allowed=False,
        )
        db.add(data_object)
        db.flush()
        for column in obj.columns:
            db.add(
                ColumnMetadata(
                    tenant_id=auth.tenant_id,
                    object_id=data_object.id,
                    name=column.name,
                    data_type=column.data_type,
                    nullable=column.nullable,
                    is_primary_key=column.is_primary_key,
                    has_default=column.has_default,
                    sensitivity=column.sensitivity,
                )
            )
    audit.record(
        db,
        auth,
        "source.created",
        "source",
        source.id,
        detail={"connector_type": "postgres", "objects": len(discovered)},
    )
    db.commit()
    return source_out(db, source)


@router.post("/sources/{source_id}/test", response_model=ConnectionTestOut)
async def test_source(source_id: str, auth: Auth, db: Db) -> ConnectionTestOut:
    auth.require("manage_sources")
    source = _get_source(db, auth, source_id)
    try:
        connector = build_connector(source)
        result = await connector.test_connection()
        if result.ok:
            source.capabilities = (await connector.get_capabilities()).as_dict()
    except ConnectorError as exc:
        result_ok, message, detail = False, exc.safe_message, {"category": exc.category}
    else:
        result_ok, message, detail = result.ok, result.message, result.detail
    source.last_tested_at = datetime.now(UTC)
    source.status = "connected" if result_ok else "error"
    audit.record(
        db,
        auth,
        "source.tested",
        "source",
        source.id,
        outcome="success" if result_ok else "error",
        detail={"category": detail.get("category")},
    )
    db.commit()
    return ConnectionTestOut(ok=result_ok, message=message, detail=detail, tested_at=datetime.now(UTC))


@router.get("/sources/{source_id}/objects", response_model=list[ObjectOut])
def list_objects(source_id: str, auth: Auth, db: Db) -> list[ObjectOut]:
    source = _get_source(db, auth, source_id)
    objects = (
        db.execute(select(DataObject).where(DataObject.source_id == source.id).order_by(DataObject.name))
        .scalars()
        .all()
    )
    return [object_out(db, obj) for obj in objects]


@router.put("/sources/{source_id}/scope", response_model=SourceOut)
def update_scope(source_id: str, payload: ScopeUpdate, auth: Auth, db: Db) -> SourceOut:
    auth.require("manage_sources")
    source = _get_source(db, auth, source_id)
    objects = db.execute(select(DataObject).where(DataObject.source_id == source.id)).scalars().all()
    allowed = {name.lower() for name in payload.allowed_objects}
    for obj in objects:
        obj.is_allowed = obj.name.lower() in allowed

    excluded = {item.lower() for item in payload.excluded_columns}
    columns = (
        db.execute(
            select(ColumnMetadata)
            .join(DataObject, ColumnMetadata.object_id == DataObject.id)
            .where(DataObject.source_id == source.id)
        )
        .scalars()
        .all()
    )
    object_names = {obj.id: obj.name.lower() for obj in objects}
    for column in columns:
        key = f"{object_names.get(column.object_id, '')}.{column.name.lower()}"
        column.is_excluded = key in excluded

    source.schema_version += 1
    audit.record(
        db,
        auth,
        "source.scope_updated",
        "source",
        source.id,
        detail={"allowed_objects": sorted(allowed), "excluded_columns": sorted(excluded)},
    )
    db.commit()
    return source_out(db, source)


@router.post("/sources/{source_id}/refresh-schema", response_model=JobOut)
def refresh_schema(source_id: str, auth: Auth, db: Db) -> JobOut:
    auth.require("manage_sources")
    source = _get_source(db, auth, source_id)
    job = Job(
        tenant_id=auth.tenant_id,
        kind="schema_refresh",
        status="queued",
        result={"source_id": source.id},
        created_by=auth.user.id,
    )
    db.add(job)
    db.commit()
    jobs.schedule(job.id, jobs.refresh_schema(job.id))
    audit.record(db, auth, "source.schema_refresh_requested", "source", source.id, detail={"job_id": job.id})
    db.commit()
    return JobOut.model_validate(job)


@router.delete("/sources/{source_id}", response_model=SourceOut)
def disconnect_source(source_id: str, auth: Auth, db: Db) -> SourceOut:
    auth.require("manage_sources")
    source = _get_source(db, auth, source_id)
    source.status = "disconnected"
    source.secret_ref = None
    source.freshness_mode = "disconnected"
    for metric in db.execute(select(MetricDefinition).where(MetricDefinition.source_id == source.id)).scalars().all():
        metric.status = "retired"
    audit.record(db, auth, "source.disconnected", "source", source.id)
    db.commit()
    return source_out(db, source)


@router.post("/sources/{source_id}/reset-demo", response_model=SourceOut)
def reset_demo_source(source_id: str, auth: Auth, db: Db) -> SourceOut:
    """Restore this workspace's demo sandbox from the generated dataset. Never touches other tenants."""
    auth.require("manage_sources")
    source = _get_source(db, auth, source_id)
    if source.connector_type != "demo_commerce" or not (source.config or {}).get("sandbox"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "NOT_A_SANDBOX",
                "message": "Only the demo sandbox can be reset. Real sources are never overwritten.",
            },
        )
    settings = get_settings()
    target = Path(source.config["path"])
    if not settings.demo_source_path.exists():
        build_demo_database(settings.demo_source_path)
    shutil.copyfile(settings.demo_source_path, target)
    source.schema_version += 1
    source.last_schema_refresh_at = datetime.now(UTC)
    audit.record(db, auth, "source.demo_reset", "source", source.id, detail={"path_scope": "sandbox"})
    db.commit()
    return source_out(db, source)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, auth: Auth, db: Db) -> JobOut:
    job = db.get(Job, job_id)
    if job is None or job.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND", "message": "Job not found."})
    return JobOut.model_validate(job)


def _get_source(db: Db, auth: Auth, source_id: str) -> DataSource:
    source = db.get(DataSource, source_id)
    if source is None or source.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "SOURCE_NOT_FOUND", "message": "Source not found."})
    return source


@router.get("/sources/{source_id}/catalog-preview")
async def catalog_preview(source_id: str, auth: Auth, db: Db) -> dict:
    """Context helper for the metric builder: allowed objects with columns."""
    source = _get_source(db, auth, source_id)
    catalog = load_catalog(db, auth.tenant_id, source)
    return {
        "source_id": source.id,
        "dialect": source.dialect,
        "objects": [
            {
                "name": obj.name,
                "columns": [
                    {"name": column.name, "data_type": column.data_type}
                    for column in obj.columns
                    if not column.is_excluded
                ],
            }
            for obj in catalog.objects.values()
        ],
    }
