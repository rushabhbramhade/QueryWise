from __future__ import annotations

from pathlib import Path

from ..models import DataSource
from ..secrets import SecretStore
from .base import Connector, ConnectorError, ErrorCategory
from .postgres_source import PostgresConnector
from .sqlite_source import SQLiteConnector


def build_connector(source: DataSource) -> Connector:
    if source.connector_type in {"demo_commerce", "sqlite_snapshot"}:
        path = source.config.get("path")
        if not path:
            raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, "source path is not configured")
        return SQLiteConnector(
            Path(path),
            connection_mode=source.connection_mode,
            writable=bool(source.config.get("allow_writes")),
        )
    if source.connector_type == "postgres":
        password = SecretStore.get(source.secret_ref) if source.secret_ref else None
        if not password:
            raise ConnectorError(ErrorCategory.AUTH_FAILED, "credential reference is missing")
        config = source.config
        return PostgresConnector(
            host=config["host"],
            port=int(config.get("port", 5432)),
            database=config["database"],
            username=config["username"],
            password=password,
            ssl_mode=config.get("ssl_mode", "require"),
            allow_private=bool(config.get("allow_private_network", False)),
        )
    raise ConnectorError(ErrorCategory.CAPABILITY_NOT_SUPPORTED, f"unknown connector type {source.connector_type}")
