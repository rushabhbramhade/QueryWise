from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ..models import utcnow


class ErrorCategory(str):
    AUTH_FAILED = "AUTH_FAILED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    CONNECTION_TIMEOUT = "CONNECTION_TIMEOUT"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    RATE_LIMITED = "RATE_LIMITED"
    SCHEMA_CHANGED = "SCHEMA_CHANGED"
    OBJECT_NOT_FOUND = "OBJECT_NOT_FOUND"
    QUERY_REJECTED = "QUERY_REJECTED"
    QUERY_TIMEOUT = "QUERY_TIMEOUT"
    CANCELLED = "CANCELLED"
    SYNC_FAILED = "SYNC_FAILED"
    CAPABILITY_NOT_SUPPORTED = "CAPABILITY_NOT_SUPPORTED"
    UNKNOWN_CONNECTOR_ERROR = "UNKNOWN_CONNECTOR_ERROR"


SAFE_MESSAGES: dict[str, str] = {
    ErrorCategory.AUTH_FAILED: "We could not authenticate with this source. Check the credentials or reconnect.",
    ErrorCategory.PERMISSION_DENIED: "This account is not permitted to access that data.",
    ErrorCategory.CONNECTION_TIMEOUT: "The source did not respond in time. Check network access and try again.",
    ErrorCategory.SOURCE_UNAVAILABLE: "The source is currently unavailable. Try again shortly.",
    ErrorCategory.RATE_LIMITED: "The source is rate limiting requests. Try again shortly.",
    ErrorCategory.SCHEMA_CHANGED: "The source structure changed. Refresh the schema before asking again.",
    ErrorCategory.OBJECT_NOT_FOUND: "That table or column is no longer available in this source.",
    ErrorCategory.QUERY_REJECTED: "The generated query was blocked by the safety policy.",
    ErrorCategory.QUERY_TIMEOUT: "The query took longer than the allowed time and was stopped.",
    ErrorCategory.CANCELLED: "The query was cancelled.",
    ErrorCategory.SYNC_FAILED: "The last data synchronization failed.",
    ErrorCategory.CAPABILITY_NOT_SUPPORTED: "This source does not support that operation.",
    ErrorCategory.UNKNOWN_CONNECTOR_ERROR: "The source returned an unexpected error.",
}


class ConnectorError(Exception):
    """Normalized connector failure. Never carries credentials or row values."""

    def __init__(self, category: str, diagnostic: str = ""):
        super().__init__(category)
        self.category = category
        self.diagnostic = diagnostic
        self.safe_message = SAFE_MESSAGES.get(category, SAFE_MESSAGES[ErrorCategory.UNKNOWN_CONNECTOR_ERROR])

    def as_dict(self) -> dict[str, str]:
        return {"category": self.category, "message": self.safe_message, "diagnostic": self.diagnostic}


class CapabilityNotSupported(ConnectorError):
    def __init__(self, operation: str):
        super().__init__(ErrorCategory.CAPABILITY_NOT_SUPPORTED, f"{operation} is not supported")


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool = True
    is_primary_key: bool = False
    sensitivity: str = "none"
    has_default: bool = False


@dataclass
class ObjectInfo:
    name: str
    schema_name: str
    kind: str
    columns: list[ColumnInfo]
    row_estimate: int | None = None


@dataclass
class ConnectionTest:
    ok: bool
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
    tested_at: datetime = field(default_factory=utcnow)


@dataclass
class ConnectorCapabilities:
    connector_type: str
    connector_version: str
    dialect: str
    connection_modes: list[str]
    capabilities: list[str]
    supported_object_types: list[str]
    freshness_semantics: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "connector_type": self.connector_type,
            "connector_version": self.connector_version,
            "dialect": self.dialect,
            "connection_modes": self.connection_modes,
            "capabilities": self.capabilities,
            "write_capabilities": [
                operation
                for operation, capability in (
                    ("create", "insert"),
                    ("update", "update"),
                    ("delete", "delete"),
                )
                if capability in self.capabilities
            ],
            "supported_object_types": self.supported_object_types,
            "freshness_semantics": self.freshness_semantics,
        }


@dataclass
class QueryRequest:
    sql: str
    params: dict[str, Any]
    max_rows: int
    timeout_ms: int


@dataclass
class QueryResultData:
    columns: list[dict[str, str]]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    duration_ms: int


@dataclass
class WriteRequest:
    sql: str
    params: dict[str, Any]
    timeout_ms: int


@dataclass
class WriteResult:
    affected_rows: int
    duration_ms: int
    last_row_id: int | None = None


class Connector(Protocol):
    async def test_connection(self) -> ConnectionTest: ...
    async def get_capabilities(self) -> ConnectorCapabilities: ...
    async def discover_objects(self) -> list[ObjectInfo]: ...
    async def execute_query(self, request: QueryRequest) -> QueryResultData: ...
    async def execute_write(self, request: WriteRequest) -> WriteResult: ...


SENSITIVE_HINTS = {
    "email": "contact",
    "phone": "contact",
    "address": "location",
    "ssn": "identifier",
    "tax_id": "identifier",
    "card": "financial",
    "iban": "financial",
    "salary": "financial",
    "password": "credential",
    "dob": "personal",
    "birth": "personal",
}


def infer_sensitivity(column_name: str) -> str:
    lowered = column_name.lower()
    for hint, label in SENSITIVE_HINTS.items():
        if hint in lowered:
            return label
    return "none"


def assert_safe_host(host: str, allow_private: bool = False) -> None:
    """Block loopback, link-local and cloud metadata targets unless private networking is approved."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ConnectorError(ErrorCategory.SOURCE_UNAVAILABLE, "hostname did not resolve") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if address.is_loopback or address.is_link_local or address.is_multicast:
            raise ConnectorError(ErrorCategory.PERMISSION_DENIED, "host policy blocked target address")
        if str(address) == "169.254.169.254":
            raise ConnectorError(ErrorCategory.PERMISSION_DENIED, "metadata endpoint blocked")
        if address.is_private and not allow_private:
            raise ConnectorError(
                ErrorCategory.PERMISSION_DENIED,
                "private network targets require an approved private connection",
            )
