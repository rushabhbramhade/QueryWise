from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from ..models import DataObject

FORBIDDEN_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Merge,
    exp.Command,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.TruncateTable,
    exp.Copy,
    exp.Grant,
    exp.Set,
    exp.Use,
    exp.LoadData,
)

# Scalar functions permitted in generated analytical queries.
ALLOWED_FUNCTIONS = {
    "sum",
    "count",
    "avg",
    "min",
    "max",
    "round",
    "coalesce",
    "nullif",
    "abs",
    "lower",
    "upper",
    "length",
    "substr",
    "substring",
    "strftime",
    "date",
    "datetime",
    "cast",
    "date_trunc",
    "time_to_str",
    "ts_or_ds_to_timestamp",
    "extract",
    "distinct",
}

# Operators and connectors that sqlglot models as functions.
ALLOWED_OPERATORS = {
    "and",
    "or",
    "not",
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "between",
    "like",
    "ilike",
    "is",
    "add",
    "sub",
    "mul",
    "div",
    "neg",
    "paren",
}


@dataclass
class ValidationCheck:
    name: str
    passed: bool
    detail: str


@dataclass
class ValidationResult:
    ok: bool
    sql: str
    checks: list[ValidationCheck] = field(default_factory=list)
    reason: str = ""
    code: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "status": "passed" if self.ok else "blocked",
            "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in self.checks],
            "reason": self.reason,
            "code": self.code,
        }


def _fail(checks: list[ValidationCheck], code: str, reason: str) -> ValidationResult:
    checks.append(ValidationCheck(code.lower(), False, reason))
    return ValidationResult(ok=False, sql="", checks=checks, reason=reason, code=code)


def validate_sql(
    sql: str,
    dialect: str,
    allowed_objects: dict[str, DataObject],
    max_rows: int,
    max_bytes: int = 20_000,
) -> ValidationResult:
    """Parse SQL and enforce read-only, allowlisted, bounded execution. Never trusts the generator."""
    checks: list[ValidationCheck] = []

    if len(sql.encode()) > max_bytes:
        return _fail(checks, "SQL_TOO_LARGE", "The generated query is too large to execute.")
    if "--" in sql or "/*" in sql:
        return _fail(checks, "SQL_COMMENT_BLOCKED", "SQL comments are not permitted in generated queries.")

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except ParseError:
        return _fail(checks, "SQL_PARSE_ERROR", "The generated query could not be parsed.")
    statements = [statement for statement in statements if statement is not None]
    if len(statements) != 1:
        return _fail(checks, "SQL_MULTI_STATEMENT", "Only one statement may be executed per request.")
    checks.append(ValidationCheck("single_statement", True, "Exactly one statement."))

    expression = statements[0]
    if not isinstance(expression, exp.Select):
        return _fail(checks, "SQL_NOT_SELECT", "Only read-only SELECT queries are allowed.")
    checks.append(ValidationCheck("select_only", True, "Top-level statement is SELECT."))

    for node in expression.walk():
        if isinstance(node, FORBIDDEN_NODES):
            return _fail(checks, "SQL_WRITE_BLOCKED", "Write, DDL and administrative statements are blocked.")
        if isinstance(node, (exp.Subquery, exp.CTE)):
            return _fail(checks, "SQL_SUBQUERY_BLOCKED", "Subqueries are not supported in this release.")
    checks.append(ValidationCheck("no_write_or_ddl", True, "No write, DDL or admin statements."))

    if any(isinstance(projection, exp.Star) for projection in expression.expressions):
        return _fail(checks, "SQL_STAR_SELECT", "SELECT * is not permitted; columns must be explicit.")
    checks.append(ValidationCheck("explicit_projection", True, "All selected columns are explicit."))

    table_aliases: dict[str, DataObject] = {}
    for table in expression.find_all(exp.Table):
        name = table.name.lower()
        obj = allowed_objects.get(name)
        if obj is None:
            return _fail(
                checks,
                "SQL_OBJECT_NOT_ALLOWED",
                "The query references a table that is outside the approved data scope.",
            )
        schema = (table.db or "").lower()
        if schema and schema != obj.schema_name.lower():
            return _fail(checks, "SQL_SCHEMA_NOT_ALLOWED", "The query references an unapproved schema.")
        table_aliases[table.alias_or_name.lower()] = obj
    if not table_aliases:
        return _fail(checks, "SQL_NO_SOURCE", "The query does not reference an approved object.")
    checks.append(ValidationCheck("objects_allowlisted", True, "All objects are approved for this source."))

    aliases = {projection.alias_or_name.lower() for projection in expression.expressions}
    allowed_columns: dict[str, set[str]] = {}
    excluded_columns: set[str] = set()
    for alias, obj in table_aliases.items():
        permitted: set[str] = set()
        for column in obj.columns:
            if column.is_excluded or column.sensitivity == "credential":
                excluded_columns.add(column.name.lower())
            else:
                permitted.add(column.name.lower())
        allowed_columns[alias] = permitted
        allowed_columns[obj.name.lower()] = permitted

    for column in expression.find_all(exp.Column):
        column_name = column.name.lower()
        qualifier = (column.table or "").lower()
        if not qualifier:
            # Output aliases are only valid in ORDER BY / GROUP BY, never as a source column.
            if column_name in aliases and column.find_ancestor(exp.Order, exp.Group) is not None:
                continue
            if not any(column_name in columns for columns in allowed_columns.values()):
                if column_name in excluded_columns:
                    return _fail(checks, "SQL_EXCLUDED_COLUMN", "The query references an excluded column.")
                return _fail(checks, "SQL_COLUMN_NOT_ALLOWED", "The query references an unknown or unapproved column.")
            continue
        obj_columns = allowed_columns.get(qualifier)
        if obj_columns is None:
            return _fail(checks, "SQL_UNKNOWN_ALIAS", "The query references an unknown table alias.")
        if column_name not in obj_columns:
            if column_name in excluded_columns:
                return _fail(checks, "SQL_EXCLUDED_COLUMN", "The query references an excluded column.")
            return _fail(checks, "SQL_COLUMN_NOT_ALLOWED", "The query references a column outside the approved scope.")
    checks.append(ValidationCheck("columns_allowlisted", True, "All columns are approved and not excluded."))

    for func in expression.find_all(exp.Func):
        name = func.sql_name().lower()
        if isinstance(func, exp.Anonymous):
            name = func.name.lower()
        if name in ALLOWED_OPERATORS:
            continue
        if name not in ALLOWED_FUNCTIONS:
            return _fail(checks, "SQL_FUNCTION_NOT_ALLOWED", f"Function {name} is not permitted.")
    checks.append(ValidationCheck("functions_allowlisted", True, "Only approved analytical functions are used."))

    limit = expression.args.get("limit")
    if limit is not None:
        try:
            requested = int(limit.expression.name)
        except (AttributeError, ValueError):
            return _fail(checks, "SQL_LIMIT_INVALID", "The query limit is not a constant.")
        if requested > max_rows:
            expression = expression.limit(max_rows)
            checks.append(
                ValidationCheck("row_limit_capped", True, f"Requested {requested} rows; capped at {max_rows}.")
            )
        else:
            checks.append(ValidationCheck("row_limit", True, f"Row limit {requested} is within policy."))
    else:
        expression = expression.limit(max_rows)
        checks.append(ValidationCheck("row_limit_added", True, f"Row cap of {max_rows} applied."))

    normalized = expression.sql(dialect=dialect)
    if not re.match(r"^\s*select\b", normalized, re.IGNORECASE):
        return _fail(checks, "SQL_NOT_SELECT", "Only read-only SELECT queries are allowed.")

    checks.append(ValidationCheck("statement_ready", True, "Query approved for bounded read-only execution."))
    return ValidationResult(ok=True, sql=normalized, checks=checks)


def validate_write_sql(
    sql: str,
    dialect: str,
    allowed_objects: dict[str, DataObject],
    max_bytes: int = 20_000,
) -> ValidationResult:
    """Validate a single-row write built by the Action Engine.

    This is deliberately narrower than the read guard: one statement, one approved table,
    parameters only (never literals), and a primary-key equality predicate for updates and
    deletes so a statement can never touch more than one record.
    """
    checks: list[ValidationCheck] = []

    if len(sql.encode()) > max_bytes:
        return _fail(checks, "SQL_TOO_LARGE", "The generated statement is too large to execute.")
    if "--" in sql or "/*" in sql:
        return _fail(checks, "SQL_COMMENT_BLOCKED", "SQL comments are not permitted in write statements.")

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except ParseError:
        return _fail(checks, "SQL_PARSE_ERROR", "The write statement could not be parsed.")
    statements = [statement for statement in statements if statement is not None]
    if len(statements) != 1:
        return _fail(checks, "SQL_MULTI_STATEMENT", "Only one write statement may be executed per action.")
    checks.append(ValidationCheck("single_statement", True, "Exactly one statement."))

    expression = statements[0]
    if not isinstance(expression, (exp.Insert, exp.Update, exp.Delete)):
        return _fail(checks, "SQL_NOT_WRITE", "Only INSERT, UPDATE and DELETE are allowed here.")
    checks.append(ValidationCheck("single_operation", True, f"Statement is {type(expression).__name__.upper()}."))

    for node in expression.walk():
        if isinstance(node, (exp.Create, exp.Drop, exp.Alter, exp.TruncateTable, exp.Grant, exp.Command, exp.Merge)):
            return _fail(checks, "SQL_DDL_BLOCKED", "Schema and administrative statements are blocked.")
        if isinstance(node, (exp.Subquery, exp.CTE, exp.Select)):
            return _fail(checks, "SQL_SUBQUERY_BLOCKED", "Subqueries are not permitted in write statements.")
        if isinstance(node, exp.Or):
            return _fail(checks, "SQL_OR_BLOCKED", "OR predicates are not permitted in write statements.")
    checks.append(ValidationCheck("no_ddl_or_subquery", True, "No DDL, subquery or OR predicate."))

    tables = list(expression.find_all(exp.Table))
    if len(tables) != 1:
        return _fail(checks, "SQL_MULTI_TABLE", "A write statement must target exactly one table.")
    table = tables[0]
    obj = allowed_objects.get(table.name.lower())
    if obj is None:
        return _fail(checks, "SQL_OBJECT_NOT_ALLOWED", "The statement targets a table outside the approved scope.")
    schema = (table.db or "").lower()
    if schema and schema != obj.schema_name.lower():
        return _fail(checks, "SQL_SCHEMA_NOT_ALLOWED", "The statement targets an unapproved schema.")
    if obj.kind != "table":
        return _fail(checks, "SQL_OBJECT_READ_ONLY", "Views and derived objects are read-only.")
    checks.append(ValidationCheck("objects_allowlisted", True, "The target table is approved and writable."))

    permitted = {
        column.name.lower()
        for column in obj.columns
        if not column.is_excluded and column.sensitivity != "credential"
    }
    primary_keys = {column.name.lower() for column in obj.columns if column.is_primary_key}

    def _check_column(name: str) -> str | None:
        lowered = name.lower()
        if lowered not in permitted:
            return "SQL_COLUMN_NOT_ALLOWED"
        return None

    if isinstance(expression, exp.Insert):
        target = expression.this
        columns = [column.name for column in target.expressions] if isinstance(target, exp.Schema) else []
        if not columns:
            return _fail(checks, "SQL_COLUMNS_REQUIRED", "An insert must name its columns.")
        for name in columns:
            code = _check_column(name)
            if code:
                return _fail(checks, code, f"{name} is not a writable column of {obj.name}.")
        values = expression.expression
        if isinstance(values, exp.Values):
            for tuple_expression in values.expressions:
                if len(tuple_expression.expressions) != len(columns):
                    return _fail(
                        checks,
                        "SQL_VALUES_MISMATCH",
                        "The insert has a different number of values than columns.",
                    )
                for value in tuple_expression.expressions:
                    if not isinstance(value, exp.Placeholder):
                        return _fail(checks, "SQL_LITERAL_BLOCKED", "Insert values must be bound parameters.")
        else:
            return _fail(checks, "SQL_VALUES_REQUIRED", "An insert needs an explicit VALUES list.")
        checks.append(ValidationCheck("insert_shape", True, "Insert names approved columns and binds every value."))

    if isinstance(expression, exp.Update):
        assignments = expression.expressions
        if not assignments:
            return _fail(checks, "SQL_SET_REQUIRED", "An update needs at least one assignment.")
        for assignment in assignments:
            column = assignment.this
            if not isinstance(column, exp.Column):
                return _fail(checks, "SQL_SET_INVALID", "The update assigns to an expression, not a column.")
            code = _check_column(column.name)
            if code:
                return _fail(checks, code, f"{column.name} is not a writable column of {obj.name}.")
            if column.name.lower() in primary_keys:
                return _fail(checks, "SQL_KEY_IMMUTABLE", "Primary keys cannot be updated.")
            if not isinstance(assignment.expression, exp.Placeholder):
                return _fail(checks, "SQL_LITERAL_BLOCKED", "Update values must be bound parameters.")
        checks.append(ValidationCheck("update_shape", True, "Update assigns approved columns to bound values."))

    if isinstance(expression, (exp.Update, exp.Delete)):
        where = expression.args.get("where")
        if where is None:
            return _fail(checks, "SQL_WHERE_REQUIRED", "An update or delete must identify one record.")
        predicate = where.this
        if not isinstance(predicate, exp.EQ):
            return _fail(checks, "SQL_PREDICATE_INVALID", "Updates and deletes must filter by primary key equality.")
        column = predicate.this
        if not isinstance(column, exp.Column) or not isinstance(predicate.expression, exp.Placeholder):
            return _fail(checks, "SQL_PREDICATE_INVALID", "Updates and deletes must filter by primary key equality.")
        if column.name.lower() not in primary_keys:
            return _fail(checks, "SQL_PREDICATE_NOT_KEY", "Updates and deletes must filter on a primary key.")
        if expression.args.get("limit") is not None:
            return _fail(checks, "SQL_LIMIT_UNSUPPORTED", "A key-scoped statement must not carry a limit.")
        checks.append(ValidationCheck("key_scoped", True, "The statement is scoped to one primary key."))

    checks.append(ValidationCheck("statement_ready", True, "Statement approved for single-record execution."))
    return ValidationResult(ok=True, sql=expression.sql(dialect=dialect), checks=checks)
