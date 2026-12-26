"""Browse approved tables and their rows. Reads only: every change goes through /actions."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from ..connectors.base import QueryRequest as ConnectorQueryRequest
from ..connectors.registry import build_connector
from ..engine.actions import REQUIRED_PERMISSION, _run_async, write_capabilities
from ..engine.guard import validate_sql
from ..engine.semantic import Catalog, load_catalog
from ..models import DataObject, DataSource
from ..schemas import DataColumnOut, DataObjectOut, DataRowsOut
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1/data", tags=["data"])

MAX_PAGE = 100


def _source(db: Db, auth: Auth) -> DataSource:
    source = (
        db.execute(
            select(DataSource)
            .where(DataSource.tenant_id == auth.tenant_id, DataSource.status == "connected")
            .order_by(DataSource.created_at)
        )
        .scalars()
        .first()
    )
    if source is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "SOURCE_NOT_AVAILABLE", "message": "No connected data source is available."},
        )
    return source


def _catalog(db: Db, auth: Auth) -> tuple[DataSource, Catalog]:
    source = _source(db, auth)
    return source, load_catalog(db, auth.tenant_id, source)


def _visible_columns(obj: DataObject) -> list:
    return [
        column
        for column in sorted(obj.columns, key=lambda item: item.name)
        if not column.is_excluded and column.sensitivity != "credential"
    ]


def _primary_key(obj: DataObject) -> str | None:
    for column in obj.columns:
        if column.is_primary_key:
            return column.name
    return None


def _writable_operations(auth: Auth, source: DataSource, obj: DataObject) -> list[str]:
    if obj.kind != "table" or _primary_key(obj) is None:
        return []
    capabilities = write_capabilities(source)
    return [
        operation
        for operation in ("create", "update", "delete")
        if operation in capabilities and auth.can(REQUIRED_PERMISSION[operation])
    ]


def _object_out(auth: Auth, obj: DataObject, source: DataSource) -> DataObjectOut:
    return DataObjectOut(
        name=obj.name,
        label=obj.name.replace("_", " ").title(),
        kind=obj.kind,
        row_estimate=obj.row_estimate,
        description=obj.description,
        primary_key=_primary_key(obj),
        writable_operations=_writable_operations(auth, source, obj),
        columns=[
            DataColumnOut(
                name=column.name,
                label=column.name.replace("_", " ").title(),
                data_type=column.data_type,
                nullable=column.nullable,
                primary_key=column.is_primary_key,
                has_default=column.has_default,
                sensitive=column.sensitivity != "none",
                description=column.description,
            )
            for column in _visible_columns(obj)
        ],
    )


@router.get("/objects", response_model=list[DataObjectOut])
def list_objects(auth: Auth, db: Db) -> list[DataObjectOut]:
    auth.require("query")
    source, catalog = _catalog(db, auth)
    objects = [obj for obj in catalog.objects.values() if obj.kind == "table"]
    return [_object_out(auth, obj, source) for obj in sorted(objects, key=lambda item: item.name)]


def _rows_sql(obj: DataObject, columns: list, limit: int, offset: int) -> str:
    names = ", ".join(f'"{column.name}"' for column in columns)
    order = _primary_key(obj) or columns[0].name
    return f'SELECT {names} FROM "{obj.name}" ORDER BY "{order}" LIMIT {limit} OFFSET {offset}'


@router.get("/objects/{object_name}/rows", response_model=DataRowsOut)
def object_rows(
    object_name: str,
    auth: Auth,
    db: Db,
    limit: int = Query(default=25, ge=1, le=MAX_PAGE),
    offset: int = Query(default=0, ge=0),
) -> DataRowsOut:
    auth.require("query")
    source, catalog = _catalog(db, auth)
    obj = catalog.objects.get(object_name.strip().lower())
    if obj is None or obj.kind != "table":
        raise HTTPException(
            status_code=404,
            detail={"code": "OBJECT_NOT_IN_SCOPE", "message": "That table is not approved in this workspace."},
        )
    columns = _visible_columns(obj)
    if not columns:
        raise HTTPException(
            status_code=409,
            detail={"code": "NO_READABLE_COLUMNS", "message": "Every column of that table is restricted."},
        )

    sql = _rows_sql(obj, columns, limit + 1, offset)
    validation = validate_sql(sql, source.dialect, {obj.name.lower(): obj}, max_rows=limit + 1)
    if not validation.ok:  # pragma: no cover - the SQL is built here
        raise HTTPException(
            status_code=409,
            detail={"code": "READ_BLOCKED", "message": "Those rows cannot be read safely."},
        )

    connector = build_connector(source)
    try:
        result = _run_async(
            connector.execute_query(
                ConnectorQueryRequest(
                    sql=validation.sql, params={}, max_rows=limit + 1, timeout_ms=15_000
                )
            )
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as a stable API error
        raise HTTPException(
            status_code=502,
            detail={"code": "SOURCE_UNAVAILABLE", "message": "The data source did not answer the read."},
        ) from exc

    rows: list[dict[str, Any]] = list(result.rows)
    has_more = len(rows) > limit
    return DataRowsOut(
        object=obj.name,
        primary_key=_primary_key(obj),
        writable_operations=_writable_operations(auth, source, obj),
        columns=[column.name for column in columns],
        labels={column.name: column.name.replace("_", " ").title() for column in columns},
        rows=rows[:limit],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )
