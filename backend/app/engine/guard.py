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
