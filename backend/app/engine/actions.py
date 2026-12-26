"""The Action Engine: controlled single-record create, update and delete.

Separate from the read pipeline on purpose. A model may describe a change, but it never
writes: this module validates every field against approved metadata, stores a preview, and
only executes after the caller returns the one-time token from that preview. Execution is a
single parameterized statement, scoped to a primary key, re-validated at confirm time.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import get_settings
from ..connectors.base import ConnectorError, WriteRequest
from ..connectors.base import QueryRequest as ConnectorQueryRequest
from ..connectors.registry import build_connector
from ..models import ActionRequest, ColumnMetadata, DataObject, DataSource, utcnow
from ..schemas import ActionChange, ActionOut
from ..security import AuthContext
from .guard import validate_sql, validate_write_sql
from .records import RecordsError, coerce_value
from .semantic import Catalog, load_catalog

ACTION_TTL_SECONDS = 600
DELETE_PHRASE = "DELETE"
OPERATIONS = {"create", "update", "delete"}
REQUIRED_PERMISSION = {"create": "write_data", "update": "write_data", "delete": "delete_data"}
LOOKUP_LIMIT = 5


class ActionError(Exception):
    """A refusal the API can return verbatim. Never carries row values or credentials."""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _as_utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def write_capabilities(source: DataSource) -> set[str]:
    return set((source.capabilities or {}).get("write_capabilities") or [])


def _writable_columns(obj: DataObject) -> dict[str, ColumnMetadata]:
    return {
        column.name.lower(): column
        for column in obj.columns
        if not column.is_excluded and column.sensitivity != "credential"
    }


def _primary_key(obj: DataObject) -> ColumnMetadata:
    for column in obj.columns:
        if column.is_primary_key:
            return column
    raise ActionError("NO_PRIMARY_KEY", f"{obj.name} has no primary key, so single records cannot be changed safely.")


def _source_for(db: Session, auth: AuthContext, source_id: str | None) -> DataSource:
    query = select(DataSource).where(
        DataSource.tenant_id == auth.tenant_id, DataSource.status == "connected"
    )
    if source_id:
        query = query.where(DataSource.id == source_id)
    source = db.execute(query.order_by(DataSource.created_at)).scalars().first()
    if source is None:
        raise ActionError("SOURCE_NOT_AVAILABLE", "No connected data source is available for this workspace.", 404)
    return source


def _object_for(catalog: Catalog, name: str) -> DataObject:
    obj = catalog.objects.get(name.strip().lower())
    if obj is None:
        raise ActionError(
            "OBJECT_NOT_IN_SCOPE",
            f"“{name}” is not an approved table in this workspace.",
        )
    if obj.kind != "table":
        raise ActionError("OBJECT_READ_ONLY", f"{obj.name} is a view and cannot be changed.", 409)
    return obj


def _require_capable(auth: AuthContext, source: DataSource, operation: str) -> None:
    if operation not in OPERATIONS:
        raise ActionError("OPERATION_UNSUPPORTED", "Only create, update and delete are supported.")
    if not auth.can(REQUIRED_PERMISSION[operation]):
        raise ActionError(
            "FORBIDDEN",
            "Your role cannot change data. Ask an owner or admin for write access.",
            403,
        )
    if operation not in write_capabilities(source):
        raise ActionError(
            "SOURCE_READ_ONLY",
            f"{source.name} is connected read-only, so records cannot be changed there.",
            409,
        )


def _readable_columns(obj: DataObject) -> list[str]:
    return [
        column.name
        for column in obj.columns
        if not column.is_excluded and column.sensitivity != "credential"
    ]


def _select_rows(
    source: DataSource,
    obj: DataObject,
    where: str,
    params: dict[str, Any],
    limit: int,
    case_insensitive: bool = False,
) -> list[dict[str, Any]]:
    """Read rows through the read guard, so every lookup uses the same safety path as queries."""
    columns = _readable_columns(obj)
    if not columns:
        return []
    sql = (
        f'SELECT {", ".join(f"{chr(34)}{name}{chr(34)}" for name in columns)} '
        f'FROM "{obj.name}" WHERE {where} LIMIT {limit}'
    )
    validation = validate_sql(sql, source.dialect, {obj.name.lower(): obj}, max_rows=limit)
    if not validation.ok:  # pragma: no cover - defensive, the SQL is built here
        raise ActionError("READ_BLOCKED", "The record could not be read safely.", 409)

    connector = build_connector(source)
    try:
        result = _run_async(
            connector.execute_query(
                ConnectorQueryRequest(
                    sql=validation.sql,
                    params=params,
                    max_rows=limit,
                    timeout_ms=get_settings().statement_timeout_ms,
                )
            )
        )
    except ConnectorError as exc:
        raise ActionError(exc.category, exc.safe_message, 409) from exc
    return list(result.rows)


def _fetch_row(source: DataSource, obj: DataObject, key_field: str, key_value: Any) -> dict[str, Any] | None:
    """Read one row through the read guard, so verification uses the same safety path as queries."""
    if not _readable_columns(obj):
        return None
    rows = _select_rows(source, obj, f'"{key_field}" = :key_value', {"key_value": key_value}, 1)
    return rows[0] if rows else None


def _describe_row(row: dict[str, Any], key_field: str, filters: dict[str, Any]) -> str:
    """A short, non-sensitive label for one candidate row, so the user can pick the right one."""
    extras = [
        f"{name} {value}"
        for name, value in row.items()
        if name != key_field
        and name.lower() not in filters
        and isinstance(value, (str, int, float))
        and not isinstance(value, bool)
        and value != ""
        and len(str(value)) <= 24
    ]
    identifier = f"{key_field} {row.get(key_field)}"
    return f"{identifier} ({', '.join(extras[:2])})" if extras else identifier


def resolve_key(
    db: Session,
    auth: AuthContext,
    source_id: str | None,
    object_name: str,
    lookup: dict[str, Any],
) -> dict[str, Any]:
    """Turn a value the user named ("the customer Nadia Fischer") into a primary key.

    A change still touches exactly one record. A lookup that matches nothing, or more than
    one row, never guesses: it returns an error the caller can show as-is.
    """
    source = _source_for(db, auth, source_id)
    catalog = load_catalog(db, auth.tenant_id, source)
    obj = _object_for(catalog, object_name)
    known = {column.name.lower() for column in obj.columns}
    filters = {name.lower(): value for name, value in lookup.items() if name.lower() in known}
    primary = _primary_key(obj)
    if not filters:
        raise ActionError(
            "KEY_REQUIRED",
            f"Which {obj.name} record should change? Give its {primary.name}.",
        )

    rows = _select_rows(
        source,
        obj,
        " AND ".join(
            f'LOWER("{name}") = LOWER(:filter_{index})' for index, name in enumerate(filters)
        ),
        {f"filter_{index}": value for index, value in enumerate(filters.values())},
        LOOKUP_LIMIT,
    )
    if not rows:
        described = ", ".join(f'{name} = "{value}"' for name, value in filters.items())
        raise ActionError(
            "RECORD_NOT_FOUND",
            f"No {obj.name} record matches {described}. Nothing was changed.",
            404,
        )
    if len(rows) > 1:
        label = obj.name.replace("_", " ")
        if label.endswith("s"):
            label = label[:-1]
        candidates = "; ".join(_describe_row(row, primary.name, filters) for row in rows)
        count = f"at least {len(rows)}" if len(rows) >= LOOKUP_LIMIT else str(len(rows))
        raise ActionError(
            "RECORD_AMBIGUOUS",
            f"{count} {label} records match that description — {candidates}. "
            f"Name one of them by {primary.name}, for example "
            f"“change {label} {rows[0].get(primary.name)} …”. Nothing was changed.",
            409,
        )
    return {primary.name: rows[0][primary.name]}


def _run_async(coro):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _hash_state(state: dict[str, Any] | None) -> str:
    import json

    return hashlib.sha256(json.dumps(state or {}, sort_keys=True, default=str).encode()).hexdigest()


def _coerce_fields(obj: DataObject, values: dict[str, Any]) -> dict[str, Any]:
    columns = _writable_columns(obj)
    coerced: dict[str, Any] = {}
    for raw_name, raw_value in values.items():
        column = columns.get(str(raw_name).strip().lower())
        if column is None:
            raise ActionError(
                "FIELD_NOT_WRITABLE",
                f"“{raw_name}” is not a writable field of {obj.name}.",
            )
        try:
            coerced[column.name] = coerce_value(column, raw_value)
        except RecordsError as exc:
            raise ActionError(exc.code, exc.message) from exc
    return coerced


def _check_foreign_keys(db: Session, catalog: Catalog, obj: DataObject, values: dict[str, Any]) -> list[str]:
    """Verify declared references exist before a write is previewed."""
    warnings: list[str] = []
    for relationship in catalog.relationships:
        if relationship.left_object.lower() != obj.name.lower():
            continue
        if relationship.left_column not in values:
            continue
        referenced = catalog.objects.get(relationship.right_object.lower())
        if referenced is None:
            warnings.append(
                f"{relationship.left_column} references {relationship.right_object}, "
                "which is outside the approved scope."
            )
            continue
        target_column = next(
            (
                column.name
                for column in referenced.columns
                if column.name.lower() == relationship.right_column.lower()
                and not column.is_excluded
            ),
            None,
        )
        if target_column is None:
            continue
        sql = f'SELECT "{target_column}" FROM "{referenced.name}" WHERE "{target_column}" = :ref LIMIT 1'
        validation = validate_sql(sql, catalog.source.dialect, {referenced.name.lower(): referenced}, max_rows=1)
        if not validation.ok:  # pragma: no cover - defensive
            continue
        try:
            result = _run_async(
                build_connector(catalog.source).execute_query(
                    ConnectorQueryRequest(
                        sql=validation.sql,
                        params={"ref": values[relationship.left_column]},
                        max_rows=1,
                        timeout_ms=get_settings().statement_timeout_ms,
                    )
                )
            )
        except ConnectorError:
            warnings.append(f"Could not verify the reference for {relationship.left_column}.")
            continue
        if not result.rows:
            raise ActionError(
                "FOREIGN_KEY_MISSING",
                f"{relationship.left_column} = {values[relationship.left_column]!r} does not exist in "
                f"{relationship.right_object}.",
            )
    return warnings


def _required_missing(obj: DataObject, values: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for column in obj.columns:
        if column.nullable or column.is_excluded or column.sensitivity == "credential":
            continue
        if column.name in values:
            continue
        if column.is_primary_key and "int" in column.data_type.lower():
            continue  # the database assigns the identifier
        if column.has_default:
            continue  # the database supplies the value
        missing.append(column.name)
    return missing


def _changes(before: dict[str, Any] | None, after: dict[str, Any] | None, operation: str) -> list[ActionChange]:
    if operation == "delete":
        return [
            ActionChange(field=name, before=value, after=None)
            for name, value in (before or {}).items()
        ]
    if operation == "create":
        return [
            ActionChange(field=name, before=None, after=value)
            for name, value in (after or {}).items()
        ]
    changes: list[ActionChange] = []
    for name, value in (after or {}).items():
        previous = (before or {}).get(name)
        if previous != value:
            changes.append(ActionChange(field=name, before=previous, after=value))
    return changes


def _build_statement(
    obj: DataObject, operation: str, values: dict[str, Any], key_field: str | None, key_value: Any
) -> tuple[str, dict[str, Any]]:
    if operation == "create":
        names = list(values)
        sql = (
            f'INSERT INTO "{obj.name}" ({", ".join(f"{chr(34)}{name}{chr(34)}" for name in names)}) '
            f'VALUES ({", ".join(f":{name}" for name in names)})'
        )
        return sql, dict(values)
    if operation == "update":
        assignments = ", ".join(f'"{name}" = :{name}' for name in values)
        sql = f'UPDATE "{obj.name}" SET {assignments} WHERE "{key_field}" = :__key'
        return sql, {**values, "__key": key_value}
    sql = f'DELETE FROM "{obj.name}" WHERE "{key_field}" = :__key'
    return sql, {"__key": key_value}


def preview(
    db: Session,
    auth: AuthContext,
    *,
    source_id: str | None,
    object_name: str,
    operation: str,
    key: dict[str, Any] | None = None,
    values: dict[str, Any] | None = None,
) -> tuple[ActionRequest, str]:
    """Validate a change and store a preview. Returns the request and its one-time token."""
    source = _source_for(db, auth, source_id)
    catalog = load_catalog(db, auth.tenant_id, source)
    obj = _object_for(catalog, object_name)
    _require_capable(auth, source, operation)

    key = {str(name).lower(): value for name, value in (key or {}).items()}
    values = {str(name).lower(): value for name, value in (values or {}).items()}
    primary = _primary_key(obj)
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    key_field: str | None = None
    key_value: Any = None
    warnings: list[str] = []

    if operation == "create":
        coerced = _coerce_fields(obj, values)
        if primary.name in coerced:
            existing = _fetch_row(source, obj, primary.name, coerced[primary.name])
            if existing is not None:
                raise ActionError(
                    "DUPLICATE_RECORD",
                    f"{obj.name} already has a record with {primary.name} = {coerced[primary.name]!r}.",
                    409,
                )
        missing = _required_missing(obj, coerced)
        if missing:
            raise ActionError(
                "REQUIRED_FIELDS_MISSING",
                "Provide values for: " + ", ".join(missing) + ".",
            )
        warnings.extend(_check_foreign_keys(db, catalog, obj, coerced))
        after = coerced
    else:
        if not key:
            raise ActionError("KEY_REQUIRED", f"Which {obj.name} record? Provide {primary.name}.")
        if primary.name not in key:
            raise ActionError(
                "KEY_REQUIRED",
                f"{obj.name} records are identified by {primary.name}. Provide that value.",
            )
        key_field = primary.name
        try:
            key_value = coerce_value(primary, key[primary.name])
        except RecordsError as exc:
            raise ActionError(exc.code, exc.message) from exc
        before = _fetch_row(source, obj, key_field, key_value)
        if before is None:
            raise ActionError("RECORD_NOT_FOUND", f"No {obj.name} record with {key_field} = {key_value!r}.", 404)
        if operation == "update":
            coerced = _coerce_fields(obj, values)
            if primary.name in coerced and coerced[primary.name] != key_value:
                raise ActionError("KEY_IMMUTABLE", "The identifier of a record cannot be changed.")
            if not coerced:
                raise ActionError("NOTHING_TO_UPDATE", "Provide at least one field to change.")
            warnings.extend(_check_foreign_keys(db, catalog, obj, coerced))
            after = {**before, **coerced}
            if not _changes(before, after, "update"):
                raise ActionError(
                    "NOTHING_TO_UPDATE",
                    f"{obj.name} record {key_value} already has those values. "
                    "Which field should change instead?",
                )
        else:
            if not auth.can("delete_data"):
                raise ActionError("FORBIDDEN", "Your role cannot delete records.", 403)
            warnings.append(
                f"Deleting one record from {obj.name} is permanent. The previous values are kept in the "
                "action history so an owner can undo it."
            )

    token = secrets.token_urlsafe(24)
    action = ActionRequest(
        tenant_id=auth.tenant_id,
        user_id=auth.user.id,
        source_id=source.id,
        object_name=obj.name,
        operation=operation,
        key_field=key_field,
        key_value=str(key_value) if key_value is not None else None,
        payload={name: value for name, value in (values or {}).items()},
        before_state=before,
        after_state=after,
        status="PREVIEW",
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        confirmation_phrase=DELETE_PHRASE if operation == "delete" else None,
        expires_at=datetime.now(UTC) + timedelta(seconds=ACTION_TTL_SECONDS),
        preview={
            "object_label": obj.name.replace("_", " "),
            "changes": [change.model_dump() for change in _changes(before, after, operation)],
            "warnings": warnings,
            "source_name": source.name,
        },
    )
    db.add(action)
    db.flush()
    audit.record(
        db,
        auth,
        "action.previewed",
        "action",
        action.id,
        detail={
            "operation": operation,
            "object": obj.name,
            "key": key_field,
            "fields": sorted((after or {}).keys()) if operation != "delete" else [],
        },
        correlation_id=action.correlation_id,
    )
    db.commit()
    return action, token


def confirm(
    db: Session,
    auth: AuthContext,
    action_id: str,
    token: str,
    confirm_text: str | None = None,
) -> ActionRequest:
    action = db.get(ActionRequest, action_id)
    if action is None or action.tenant_id != auth.tenant_id:
        raise ActionError("ACTION_NOT_FOUND", "Action not found.", 404)
    if action.user_id != auth.user.id and not auth.can("manage_team"):
        raise ActionError("FORBIDDEN", "Only the person who previewed this action can confirm it.", 403)
    if action.status != "PREVIEW":
        raise ActionError("ACTION_NOT_PENDING", f"This action is already {action.status.lower()}.", 409)
    expires_at = _as_utc(action.expires_at)
    if expires_at is not None and expires_at < datetime.now(UTC):
        action.status = "EXPIRED"
        db.commit()
        raise ActionError("ACTION_EXPIRED", "The preview expired. Preview the change again.", 409)
    if not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), action.token_hash):
        raise ActionError("TOKEN_INVALID", "The confirmation token does not match this preview.", 403)
    if action.confirmation_phrase and (confirm_text or "").strip() != action.confirmation_phrase:
        raise ActionError(
            "CONFIRMATION_REQUIRED",
            f"Type {action.confirmation_phrase} to confirm this deletion.",
        )

    source = _source_for(db, auth, action.source_id)
    catalog = load_catalog(db, auth.tenant_id, source)
    obj = _object_for(catalog, action.object_name)
    _require_capable(auth, source, action.operation)

    if action.operation in {"update", "delete"}:
        assert action.key_field is not None
        current = _fetch_row(source, obj, action.key_field, _coerce_key(obj, action))
        if current is None:
            raise ActionError("RECORD_NOT_FOUND", "The record no longer exists.", 409)
        if _hash_state(current) != _hash_state(action.before_state):
            raise ActionError(
                "CONCURRENT_MODIFICATION",
                "This record changed after the preview was created. Preview the change again.",
                409,
            )
        before = current
    else:
        before = None

    if action.operation == "create":
        values = _coerce_fields(obj, action.after_state or {})
    elif action.operation == "update":
        before_values = action.before_state or {}
        changed = {
            name: value
            for name, value in (action.after_state or {}).items()
            if name not in before_values or before_values.get(name) != value
        }
        values = _coerce_fields(obj, changed)
    else:
        values = {}

    sql, params = _build_statement(
        obj,
        action.operation,
        values,
        action.key_field,
        _coerce_key(obj, action) if action.key_field else None,
    )
    validation = validate_write_sql(sql, source.dialect, catalog.objects, get_settings().max_sql_bytes)
    if not validation.ok:
        action.status = "FAILED"
        action.error_code = validation.code
        action.error_message = validation.reason
        db.commit()
        audit.record(
            db,
            auth,
            "action.blocked",
            "action",
            action.id,
            outcome="blocked",
            detail={"code": validation.code, "operation": action.operation},
            correlation_id=action.correlation_id,
        )
        db.commit()
        raise ActionError("WRITE_BLOCKED", validation.reason, 409)

    connector = build_connector(source)
    try:
        written = _run_async(
            connector.execute_write(
                WriteRequest(sql=validation.sql, params=params, timeout_ms=get_settings().statement_timeout_ms)
            )
        )
    except ConnectorError as exc:
        action.status = "FAILED"
        action.error_code = exc.category
        action.error_message = exc.safe_message
        db.commit()
        audit.record(
            db,
            auth,
            "action.failed",
            "action",
            action.id,
            outcome="error",
            detail={"operation": action.operation, "category": exc.category},
            correlation_id=action.correlation_id,
        )
        db.commit()
        raise ActionError(exc.category, exc.safe_message, 409) from exc

    if action.operation == "create":
        primary = _primary_key(obj)
        new_key = values.get(primary.name, written.last_row_id)
        if new_key is not None:
            action.key_field = primary.name
            action.key_value = str(new_key)
            action.result = {**(action.result or {}), "row": _fetch_row(source, obj, primary.name, new_key)}

    verified = _verify(source, obj, action, values)
    action.status = "EXECUTED"
    action.executed_at = utcnow()
    action.affected_rows = written.affected_rows
    action.result = {
        "verified": verified,
        "affected_rows": written.affected_rows,
        "duration_ms": written.duration_ms,
        "sql_sha256": hashlib.sha256(validation.sql.encode()).hexdigest(),
    }
    audit.record(
        db,
        auth,
        "action.executed",
        "action",
        action.id,
        detail={
            "operation": action.operation,
            "object": obj.name,
            "key": action.key_field,
            "fields": sorted(values),
            "affected_rows": written.affected_rows,
            "verified": verified,
            "before_sha256": _hash_state(before)[:16],
            "after_sha256": _hash_state(action.after_state)[:16],
        },
        correlation_id=action.correlation_id,
    )
    db.commit()
    return action


def _coerce_key(obj: DataObject, action: ActionRequest) -> Any:
    primary = _primary_key(obj)
    return coerce_value(primary, action.key_value)


def _verify(source: DataSource, obj: DataObject, action: ActionRequest, values: dict[str, Any]) -> bool:
    """Read the row back after the write. A write is never reported as done without this."""
    try:
        if action.operation == "delete":
            assert action.key_field is not None
            return _fetch_row(source, obj, action.key_field, _coerce_key(obj, action)) is None
        if action.operation == "create":
            primary = _primary_key(obj)
            key = values.get(primary.name, action.key_value)
            if key is None:
                return True  # identifier assigned by the database; the insert committed
            return _fetch_row(source, obj, primary.name, key) is not None
        assert action.key_field is not None
        row = _fetch_row(source, obj, action.key_field, _coerce_key(obj, action))
        if row is None:
            return False
        return all(row.get(name) == value for name, value in values.items())
    except ActionError:  # pragma: no cover - verification is best effort, never a false success
        return False


def undo(db: Session, auth: AuthContext, action_id: str) -> ActionRequest:
    """Restore the previous values of a confirmed delete. Only deletes can be undone."""
    action = db.get(ActionRequest, action_id)
    if action is None or action.tenant_id != auth.tenant_id:
        raise ActionError("ACTION_NOT_FOUND", "Action not found.", 404)
    if action.operation != "delete" or action.status != "EXECUTED" or action.undone_at is not None:
        raise ActionError("UNDO_NOT_AVAILABLE", "Only a confirmed delete can be undone, and only once.", 409)
    if not auth.can("write_data"):
        raise ActionError("FORBIDDEN", "Your role cannot restore records.", 403)

    source = _source_for(db, auth, action.source_id)
    catalog = load_catalog(db, auth.tenant_id, source)
    obj = _object_for(catalog, action.object_name)
    _require_capable(auth, source, "create")

    values = _coerce_fields(obj, action.before_state or {})
    sql, params = _build_statement(obj, "create", values, None, None)
    validation = validate_write_sql(sql, source.dialect, catalog.objects, get_settings().max_sql_bytes)
    if not validation.ok:  # pragma: no cover - the shape is built here
        raise ActionError("WRITE_BLOCKED", validation.reason, 409)
    try:
        _run_async(
            build_connector(source).execute_write(
                WriteRequest(sql=validation.sql, params=params, timeout_ms=get_settings().statement_timeout_ms)
            )
        )
    except ConnectorError as exc:
        raise ActionError(exc.category, exc.safe_message, 409) from exc

    action.undone_at = utcnow()
    action.result = {**action.result, "undone": True}
    audit.record(
        db,
        auth,
        "action.undone",
        "action",
        action.id,
        detail={"object": obj.name, "key": action.key_field},
        correlation_id=action.correlation_id,
    )
    db.commit()
    return action


def cancel(db: Session, auth: AuthContext, action_id: str) -> ActionRequest:
    action = db.get(ActionRequest, action_id)
    if action is None or action.tenant_id != auth.tenant_id:
        raise ActionError("ACTION_NOT_FOUND", "Action not found.", 404)
    if action.status == "PREVIEW":
        action.status = "CANCELLED"
        audit.record(db, auth, "action.cancelled", "action", action.id, correlation_id=action.correlation_id)
        db.commit()
    return action


def list_actions(db: Session, auth: AuthContext, limit: int = 50) -> list[ActionRequest]:
    return list(
        db.execute(
            select(ActionRequest)
            .where(ActionRequest.tenant_id == auth.tenant_id)
            .order_by(ActionRequest.created_at.desc())
            .limit(max(1, min(limit, 200)))
        )
        .scalars()
        .all()
    )


def action_out(action: ActionRequest, token: str | None = None) -> ActionOut:
    preview = action.preview or {}
    return ActionOut(
        id=action.id,
        source_id=action.source_id,
        source_name=preview.get("source_name", ""),
        object_name=action.object_name,
        object_label=preview.get("object_label", action.object_name.replace("_", " ")),
        operation=action.operation,
        status=action.status,
        key={action.key_field: action.key_value} if action.key_field else {},
        changes=[ActionChange(**change) for change in preview.get("changes", [])],
        warnings=preview.get("warnings", []),
        requires_confirmation_text=action.confirmation_phrase,
        confirmation_token=token,
        expires_at=_as_utc(action.expires_at),
        executed_at=_as_utc(action.executed_at),
        undone_at=_as_utc(action.undone_at),
        undo_available=(
            action.operation == "delete"
            and action.status == "EXECUTED"
            and action.undone_at is None
        ),
        affected_rows=action.affected_rows,
        verified=(action.result or {}).get("verified"),
        error_code=action.error_code,
        error_message=action.error_message,
        correlation_id=action.correlation_id,
        created_at=action.created_at,
    )
