from __future__ import annotations

import asyncio
import re
import time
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
    assert_safe_host,
    infer_sensitivity,
)

_PARAM_RE = re.compile(r":([a-zA-Z_][a-zA-Z0-9_]*)")


def _to_psycopg(sql: str) -> str:
    return _PARAM_RE.sub(lambda match: f"%({match.group(1)})s", sql)


class PostgresConnector:
    """Read-only PostgreSQL connector. Credentials arrive just-in-time from the secret store."""

    connector_type = "postgres"
    connector_version = "1.0"

    def __init__(
        self,
        host: str,
        port: int,
        database: str,
        username: str,
        password: str,
        ssl_mode: str = "require",
        allow_private: bool = False,
    ):
        self.host = host
        self.port = port
        self.database = database
        self.username = username
        self._password = password
        self.ssl_mode = ssl_mode
        self.allow_private = allow_private

    def _connect(self, timeout: int = 8):
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - optional driver
            raise ConnectorError(ErrorCategory.CAPABILITY_NOT_SUPPORTED, "psycopg driver is not installed") from exc
        assert_safe_host(self.host, allow_private=self.allow_private)
        try:
            return psycopg.connect(
                host=self.host,
                port=self.port,
                dbname=self.database,
                user=self.username,
                password=self._password,
                sslmode=self.ssl_mode,
                connect_timeout=timeout,
                autocommit=False,
            )
        except Exception as exc:  # driver raises a wide range of connection errors
            text = str(exc).lower()
            if "authentication" in text or "password" in text or "role" in text:
                raise ConnectorError(ErrorCategory.AUTH_FAILED, "authentication rejected") from exc
            if "timeout" in text or "timed out" in text:
                raise ConnectorError(ErrorCategory.CONNECTION_TIMEOUT, "connect timeout") from exc
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, type(exc).__name__) from exc

    async def test_connection(self) -> ConnectionTest:
        def _run() -> dict[str, Any]:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SHOW transaction_read_only")
                    read_only = cur.fetchone()
                    cur.execute("SELECT version()")
                    version = cur.fetchone()
                conn.rollback()
            return {"version": version[0] if version else None, "read_only": read_only[0] if read_only else None}

        try:
            detail = await asyncio.to_thread(_run)
        except ConnectorError as exc:
            return ConnectionTest(ok=False, message=exc.safe_message, detail={"category": exc.category})
        return ConnectionTest(
            ok=True,
            message="Connection succeeded.",
            detail={"dialect": "postgres", **detail},
        )

    async def get_capabilities(self) -> ConnectorCapabilities:
        return ConnectorCapabilities(
            connector_type="postgres",
            connector_version=self.connector_version,
            dialect="postgres",
            connection_modes=["live_query"],
            capabilities=[
                "schema_discovery",
                "relationships",
                "sql_query",
                "dry_run",
                "cancel_query",
            ],
            supported_object_types=["table", "view", "materialized view"],
            freshness_semantics="live",
        )

    async def discover_objects(self) -> list[ObjectInfo]:
        def _run() -> list[ObjectInfo]:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_schema, table_name, table_type
                    FROM information_schema.tables
                    WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
                    ORDER BY table_schema, table_name
                    """
                )
                tables = cur.fetchall()
                objects: list[ObjectInfo] = []
                for schema, name, kind in tables:
                    cur.execute(
                        """
                        SELECT c.column_name, c.data_type, c.is_nullable,
                               EXISTS (
                                 SELECT 1 FROM information_schema.table_constraints tc
                                 JOIN information_schema.key_column_usage kcu
                                   ON kcu.constraint_name = tc.constraint_name
                                  AND kcu.table_schema = tc.table_schema
                                 WHERE tc.constraint_type = 'PRIMARY KEY'
                                   AND tc.table_schema = c.table_schema
                                   AND tc.table_name = c.table_name
                                   AND kcu.column_name = c.column_name
                               ) AS is_pk
                        FROM information_schema.columns c
                        WHERE c.table_schema = %s AND c.table_name = %s
                        ORDER BY c.ordinal_position
                        """,
                        (schema, name),
                    )
                    columns = [
                        ColumnInfo(
                            name=col,
                            data_type=dtype.upper(),
                            nullable=nullable == "YES",
                            is_primary_key=bool(is_pk),
                            sensitivity=infer_sensitivity(col),
                        )
                        for col, dtype, nullable, is_pk in cur.fetchall()
                    ]
                    objects.append(
                        ObjectInfo(
                            name=name,
                            schema_name=schema,
                            kind="view" if "VIEW" in kind else "table",
                            columns=columns,
                        )
                    )
                conn.rollback()
                return objects

        try:
            return await asyncio.to_thread(_run)
        except ConnectorError:
            raise
        except Exception as exc:  # pragma: no cover - driver specific
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, type(exc).__name__) from exc

    async def execute_query(self, request: QueryRequest) -> QueryResultData:
        def _run() -> QueryResultData:
            started = time.perf_counter()
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute("BEGIN")
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = %s", (request.timeout_ms,))
                try:
                    cur.execute(_to_psycopg(request.sql), request.params)
                    fetched = cur.fetchmany(request.max_rows + 1)
                    description = cur.description or []
                except Exception as exc:
                    conn.rollback()
                    text = str(exc).lower()
                    if "statement timeout" in text or "canceling statement" in text:
                        raise ConnectorError(ErrorCategory.QUERY_TIMEOUT, "statement timeout") from exc
                    if "permission denied" in text:
                        raise ConnectorError(ErrorCategory.PERMISSION_DENIED, "source denied access") from exc
                    if "does not exist" in text:
                        raise ConnectorError(ErrorCategory.OBJECT_NOT_FOUND, "object missing") from exc
                    raise ConnectorError(ErrorCategory.QUERY_REJECTED, type(exc).__name__) from exc
                conn.rollback()
            truncated = len(fetched) > request.max_rows
            names = [d.name for d in description]
            rows = [dict(zip(names, row, strict=True)) for row in fetched[: request.max_rows]]
            columns = [
                {
                    "name": d.name,
                    "label": d.name,
                    "type": "number" if d.type_code in (20, 21, 23, 700, 701, 1700) else "text",
                }
                for d in description
            ]
            return QueryResultData(
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        return await asyncio.to_thread(_run)

    async def execute_write(self, request: WriteRequest) -> WriteResult:
        """Run one validated single-record write in its own transaction."""

        def _run() -> WriteResult:
            started = time.perf_counter()
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = %s", (request.timeout_ms,))
                try:
                    cur.execute(_to_psycopg(request.sql), request.params)
                    affected = cur.rowcount if cur.rowcount is not None else 0
                    conn.commit()
                except Exception as exc:
                    conn.rollback()
                    text = str(exc).lower()
                    if "unique" in text or "duplicate key" in text:
                        raise ConnectorError(ErrorCategory.QUERY_REJECTED, "duplicate key") from exc
                    if "foreign key" in text:
                        raise ConnectorError(ErrorCategory.QUERY_REJECTED, "foreign key") from exc
                    if "not-null" in text or "not null" in text:
                        raise ConnectorError(ErrorCategory.QUERY_REJECTED, "not null") from exc
                    if "permission denied" in text:
                        raise ConnectorError(ErrorCategory.PERMISSION_DENIED, "source denied write access") from exc
                    if "statement timeout" in text:
                        raise ConnectorError(ErrorCategory.QUERY_TIMEOUT, "statement timeout") from exc
                    raise ConnectorError(ErrorCategory.QUERY_REJECTED, type(exc).__name__) from exc
            return WriteResult(
                affected_rows=max(affected, 0),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        return await asyncio.to_thread(_run)

    async def get_relationships(self) -> list[dict[str, Any]]:
        def _run() -> list[dict[str, Any]]:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT tc.table_name, kcu.column_name, ccu.table_name, ccu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON kcu.constraint_name = tc.constraint_name
                     AND kcu.table_schema = tc.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_schema NOT IN ('pg_catalog', 'information_schema')
                    """
                )
                rows = cur.fetchall()
                conn.rollback()
            return [
                {
                    "left_object": left,
                    "left_column": left_col,
                    "right_object": right,
                    "right_column": right_col,
                    "cardinality": "many_to_one",
                    "origin": "declared",
                }
                for left, left_col, right, right_col in rows
            ]

        return await asyncio.to_thread(_run)
