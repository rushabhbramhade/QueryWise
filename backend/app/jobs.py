from __future__ import annotations

import asyncio
import csv
import io
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .connectors.registry import build_connector
from .db import session_scope
from .models import ColumnMetadata, DataObject, DataSource, Job, MetricDefinition

# In-process job registry. Replace with a Redis-backed worker for multi-instance deployments.
_running: dict[str, asyncio.Task] = {}


def schedule(job_id: str, coro) -> None:
    task = asyncio.create_task(coro)
    _running[job_id] = task
    task.add_done_callback(lambda _: _running.pop(job_id, None))


def _set(job_id: str, **fields: Any) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        for key, value in fields.items():
            setattr(job, key, value)


async def refresh_schema(job_id: str) -> None:
    _set(job_id, status="running", progress=10)
    try:
        with session_scope() as db:
            job = db.get(Job, job_id)
            source = db.get(DataSource, job.result.get("source_id"))
            if source is None:
                raise LookupError("source missing")
            connector = build_connector(source)
            discovered = await connector.discover_objects()
            existing = {
                obj.name: obj
                for obj in db.execute(select(DataObject).where(DataObject.source_id == source.id)).scalars()
            }
            added, changed = [], []
            for obj in discovered:
                if obj.name not in existing:
                    added.append(obj.name)
                    continue
                current_columns = {column.name: column.data_type for column in existing[obj.name].columns}
                incoming_columns = {column.name: column.data_type for column in obj.columns}
                if current_columns != incoming_columns:
                    changed.append(obj.name)
                existing[obj.name].row_estimate = obj.row_estimate
            removed = [name for name in existing if name not in {obj.name for obj in discovered}]
            source.last_schema_refresh_at = datetime.now(UTC)
            source.schema_version += 1
            job.result = {
                **job.result,
                "added": added,
                "changed": changed,
                "removed": removed,
                "schema_version": source.schema_version,
            }
            job.status = "succeeded"
            job.progress = 100
    except Exception as exc:  # job failure must surface a reason, never a secret
        _set(job_id, status="failed", error=type(exc).__name__)


def _sanitize_identifier(name: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}".strip("_")
    return cleaned[:60]


def _read_rows(path: Path, suffix: str) -> tuple[list[str], list[list[Any]]]:
    if suffix == ".csv":
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:  # pragma: no cover - defensive
            raise ValueError("unreadable_file")
        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(io.StringIO(text), dialect)
        rows = [row for row in reader if any(cell.strip() for cell in row)]
        if not rows:
            raise ValueError("empty_file")
        return [cell.strip() for cell in rows[0]], rows[1:]
    if suffix == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ValueError("xlsx_unsupported") from exc
        workbook = load_workbook(path, read_only=True, data_only=True)
        sheet = workbook.active
        rows = [[cell for cell in row] for row in sheet.iter_rows(values_only=True)]
        rows = [row for row in rows if any(cell not in (None, "") for cell in row)]
        if not rows:
            raise ValueError("empty_file")
        header = [str(cell) if cell is not None else f"column_{index + 1}" for index, cell in enumerate(rows[0])]
        return header, rows[1:]
    raise ValueError("unsupported_file_type")


def _coerce(value: Any) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _infer_type(values: list[Any]) -> str:
    sample = [value for value in values if value not in (None, "")]
    if not sample:
        return "TEXT"
    if all(isinstance(value, int) and not isinstance(value, bool) for value in sample):
        return "INTEGER"
    if all(isinstance(value, (int, float)) for value in sample):
        return "REAL"
    return "TEXT"


async def import_file(job_id: str, tenant_id: str, created_by: str, display_name: str, path: Path) -> None:
    _set(job_id, status="running", progress=15)
    try:
        header, raw_rows = _read_rows(path, path.suffix.lower())
        if len(raw_rows) > 200_000:
            raw_rows = raw_rows[:200_000]
        columns = [_sanitize_identifier(name, "column") for name in header]
        deduped: list[str] = []
        seen: dict[str, int] = {}
        for column in columns:
            if column in seen:
                seen[column] += 1
                deduped.append(f"{column}_{seen[column]}")
            else:
                seen[column] = 0
                deduped.append(column)
        columns = deduped
        table = _sanitize_identifier(Path(display_name).stem, "dataset")

        values = [[_coerce(cell) for cell in row] + [None] * (len(columns) - len(row)) for row in raw_rows]
        values = [row[: len(columns)] for row in values]
        types = [_infer_type([row[index] for row in values]) for index in range(len(columns))]

        import sqlite3

        snapshot = path.with_suffix(".snapshot.db")
        connection = sqlite3.connect(snapshot)
        try:
            column_defs = ", ".join(f'"{name}" {dtype}' for name, dtype in zip(columns, types, strict=True))
            connection.execute(f'CREATE TABLE "{table}" ({column_defs})')
            placeholders = ", ".join("?" for _ in columns)
            connection.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', values)
            connection.commit()
        finally:
            connection.close()

        _set(job_id, progress=70)
        with session_scope() as db:
            job = db.get(Job, job_id)
            source = DataSource(
                tenant_id=tenant_id,
                name=display_name[:120],
                connector_type="sqlite_snapshot",
                connection_mode="file_import",
                status="connected",
                dialect="sqlite",
                config={"path": str(snapshot), "original_filename": display_name},
                capabilities={
                    "connector_type": "sqlite",
                    "connector_version": "1.0",
                    "dialect": "sqlite",
                    "connection_modes": ["file_import"],
                    "capabilities": ["schema_discovery", "sql_query"],
                    "supported_object_types": ["table"],
                    "freshness_semantics": "uploaded_snapshot",
                },
                last_tested_at=datetime.now(UTC),
                last_schema_refresh_at=datetime.now(UTC),
                freshness_mode="uploaded_snapshot",
                freshness_watermark=datetime.now(UTC),
                schema_version=1,
                created_by=created_by,
            )
            db.add(source)
            db.flush()

            data_object = DataObject(
                tenant_id=tenant_id,
                source_id=source.id,
                schema_name="main",
                name=table,
                kind="table",
                row_estimate=len(values),
                description=f"Imported from {display_name}",
                is_allowed=True,
            )
            db.add(data_object)
            db.flush()

            distinct_counts: dict[str, int] = {}
            for index, (name, dtype) in enumerate(zip(columns, types, strict=True)):
                db.add(
                    ColumnMetadata(
                        tenant_id=tenant_id,
                        object_id=data_object.id,
                        name=name,
                        data_type=dtype,
                        nullable=True,
                        is_primary_key=False,
                        sensitivity="none",
                    )
                )
                if dtype == "TEXT":
                    distinct = len({row[index] for row in values if row[index] is not None})
                    distinct_counts[name] = distinct

            _generate_metrics(db, tenant_id, source, table, columns, types, distinct_counts)
            job.status = "succeeded"
            job.progress = 100
            job.result = {
                **job.result,
                "source_id": source.id,
                "object": table,
                "row_count": len(values),
                "columns": columns,
                "note": "Metrics were generated as drafts. An administrator must approve them before they can be used.",
            }
    except Exception as exc:
        _set(job_id, status="failed", error=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)


def _generate_metrics(
    db: Session,
    tenant_id: str,
    source: DataSource,
    table: str,
    columns: list[str],
    types: list[str],
    distinct_counts: dict[str, int],
) -> None:
    dimensions: dict[str, Any] = {}
    for name in columns:
        if distinct_counts.get(name, 999) <= 25:
            dimensions[name] = {
                "label": name.replace("_", " ").title(),
                "sql": f'"{name}"',
                "type": "text",
            }
    numeric = [(name, dtype) for name, dtype in zip(columns, types, strict=True) if dtype in {"INTEGER", "REAL"}]

    db.add(
        MetricDefinition(
            tenant_id=tenant_id,
            source_id=source.id,
            key="row_count",
            business_name="Row count",
            description=f"Number of rows in the imported table {table}.",
            synonyms=["row count", "how many rows", "number of records", "records", "rows"],
            dialect="sqlite",
            from_sql=f'"{table}" t',
            expression="COUNT(*)",
            time_column=None,
            grain="row",
            dimensions=dimensions,
            default_filters=[],
            filter_values={},
            parameters={},
            unit="number",
            owner="File import (needs review)",
            status="draft",
            version=1,
        )
    )
    for name, _dtype in numeric[:4]:
        label = name.replace("_", " ").title()
        db.add(
            MetricDefinition(
                tenant_id=tenant_id,
                source_id=source.id,
                key=f"total_{name}"[:80],
                business_name=f"Total {label}",
                description=f"Sum of {label} across the imported rows.",
                synonyms=[f"total {label.lower()}", f"sum of {label.lower()}", label.lower()],
                dialect="sqlite",
                from_sql=f'"{table}" t',
                expression=f'SUM(t."{name}")',
                time_column=None,
                grain="row",
                dimensions=dimensions,
                default_filters=[],
                filter_values={},
                parameters={},
                unit="number",
                owner="File import (needs review)",
                status="draft",
                version=1,
            )
        )
