from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from .base import (
    ColumnInfo,
    ConnectionTest,
    ConnectorCapabilities,
    ConnectorError,
    ErrorCategory,
    ObjectInfo,
    QueryRequest,
    QueryResultData,
    WriteRequest,
    WriteResult,
    infer_sensitivity,
)


class SQLiteConnector:
    """Read-only connector for SQLite sources: the demo database and uploaded file snapshots."""

    connector_type = "sqlite"
    connector_version = "1.0"

    def __init__(self, path: Path, connection_mode: str = "live_query", writable: bool = False):
        self.path = Path(path)
        self.connection_mode = connection_mode
        self.writable = writable

    def _connect(self) -> sqlite3.Connection:
        if not self.path.exists():
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, "database file is missing")
        # URI mode=ro plus query_only prevents writes even if a statement slipped past the guard.
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn

    def _connect_write(self) -> sqlite3.Connection:
        if not self.writable:
            raise ConnectorError(ErrorCategory.CAPABILITY_NOT_SUPPORTED, "this connection is read-only")
        if not self.path.exists():
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, "database file is missing")
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    async def test_connection(self) -> ConnectionTest:
        try:
            conn = self._connect()
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
        except ConnectorError as exc:
            return ConnectionTest(ok=False, message=exc.safe_message, detail={"category": exc.category})
        except sqlite3.Error as exc:
            return ConnectionTest(
                ok=False,
                message="We could not open this data source.",
                detail={"category": ErrorCategory.SOURCE_UNAVAILABLE, "diagnostic": str(exc)},
            )
        return ConnectionTest(
            ok=True,
            message="Connection succeeded.",
            detail={"dialect": "sqlite", "read_only": True},
        )

    async def get_capabilities(self) -> ConnectorCapabilities:
        return ConnectorCapabilities(
            connector_type="sqlite",
            connector_version=self.connector_version,
            dialect="sqlite",
            connection_modes=[self.connection_mode],
            capabilities=[
                "schema_discovery",
                "sql_query",
                "relationships",
                "cancel_query",
                *(["insert", "update", "delete"] if self.writable else []),
            ],
            supported_object_types=["table", "view"],
            freshness_semantics="live" if self.connection_mode == "live_query" else "uploaded_snapshot",
        )

    async def discover_objects(self) -> list[ObjectInfo]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            objects: list[ObjectInfo] = []
            for row in rows:
                columns = [
                    ColumnInfo(
                        name=col["name"],
                        data_type=(col["type"] or "TEXT").upper(),
                        nullable=not col["notnull"],
                        is_primary_key=bool(col["pk"]),
                        has_default=col["dflt_value"] is not None,
                        sensitivity=infer_sensitivity(col["name"]),
                    )
                    for col in conn.execute(f'PRAGMA table_info("{row["name"]}")').fetchall()
                ]
                try:
                    count = conn.execute(
                        f'SELECT COUNT(*) FROM (SELECT 1 FROM "{row["name"]}" LIMIT 1000000)'
                    ).fetchone()[0]
                except sqlite3.Error:
                    count = None
                objects.append(
                    ObjectInfo(
                        name=row["name"],
                        schema_name="main",
                        kind=row["type"],
                        columns=columns,
                        row_estimate=count,
                    )
                )
            return objects
        except sqlite3.Error as exc:
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, str(exc)) from exc
        finally:
            conn.close()

    async def execute_query(self, request: QueryRequest) -> QueryResultData:
        started = time.perf_counter()
        conn = self._connect()
        deadline = started + (request.timeout_ms / 1000)

        def _abort_if_slow() -> int:
            if time.perf_counter() > deadline:
                return 1
            return 0

        conn.set_progress_handler(_abort_if_slow, 1000)
        try:
            cursor = conn.execute(request.sql, request.params)
            fetched = cursor.fetchmany(request.max_rows + 1)
            truncated = len(fetched) > request.max_rows
            rows = [dict(row) for row in fetched[: request.max_rows]]
            columns = [
                {"name": desc[0], "label": desc[0], "type": "number" if _is_number(rows, desc[0]) else "text"}
                for desc in (cursor.description or [])
            ]
            duration_ms = int((time.perf_counter() - started) * 1000)
            return QueryResultData(
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                duration_ms=duration_ms,
            )
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if "interrupted" in message:
                raise ConnectorError(ErrorCategory.QUERY_TIMEOUT, "statement exceeded timeout") from exc
            if "no such table" in message or "no such column" in message:
                raise ConnectorError(ErrorCategory.OBJECT_NOT_FOUND, "object missing at execution") from exc
            raise ConnectorError(ErrorCategory.QUERY_REJECTED, str(exc)) from exc
        except sqlite3.Error as exc:
            raise ConnectorError(ErrorCategory.UNKNOWN_CONNECTOR_ERROR, str(exc)) from exc
        finally:
            conn.close()

    async def execute_write(self, request: WriteRequest) -> WriteResult:
        """Run one validated single-record write inside a transaction and commit it."""
        started = time.perf_counter()
        conn = self._connect_write()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(request.sql, request.params)
            affected = cursor.rowcount if cursor.rowcount is not None else 0
            conn.execute("COMMIT")
            return WriteResult(
                affected_rows=max(affected, 0),
                duration_ms=int((time.perf_counter() - started) * 1000),
                last_row_id=cursor.lastrowid,
            )
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            message = str(exc).lower()
            if "unique" in message or "primary key" in message:
                raise ConnectorError(ErrorCategory.QUERY_REJECTED, "duplicate key") from exc
            if "foreign key" in message:
                raise ConnectorError(ErrorCategory.QUERY_REJECTED, "foreign key") from exc
            if "not null" in message:
                raise ConnectorError(ErrorCategory.QUERY_REJECTED, "not null") from exc
            raise ConnectorError(ErrorCategory.QUERY_REJECTED, "constraint") from exc
        except sqlite3.Error as exc:
            conn.execute("ROLLBACK")
            raise ConnectorError(ErrorCategory.UNKNOWN_CONNECTOR_ERROR, str(exc)) from exc
        finally:
            conn.close()

    async def get_relationships(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            relationships: list[dict[str, Any]] = []
            tables = [
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            for table in tables:
                for fk in conn.execute(f'PRAGMA foreign_key_list("{table}")'):
                    relationships.append(
                        {
                            "left_object": table,
                            "left_column": fk["from"],
                            "right_object": fk["table"],
                            "right_column": fk["to"],
                            "cardinality": "many_to_one",
                            "origin": "declared",
                        }
                    )
            return relationships
        finally:
            conn.close()


def _is_number(rows: list[dict[str, Any]], column: str) -> bool:
    values = [row[column] for row in rows if row[column] is not None]
    return bool(values) and all(isinstance(value, (int, float)) for value in values)
