from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.engine.guard import validate_sql


def _object(name: str, columns: list[tuple[str, bool]], schema: str = "main"):
    return SimpleNamespace(
        name=name,
        schema_name=schema,
        columns=[
            SimpleNamespace(name=column, is_excluded=excluded, sensitivity="none")
            for column, excluded in columns
        ],
    )


@pytest.fixture
def allowed_objects():
    return {
        "orders": _object(
            "orders",
            [
                ("id", False),
                ("customer_id", False),
                ("status", False),
                ("ordered_at", False),
                ("email", True),
            ],
        ),
        "customers": _object("customers", [("id", False), ("country", False)]),
    }


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("DELETE FROM orders", "SQL_NOT_SELECT"),
        ("UPDATE orders SET status = 'cancelled'", "SQL_NOT_SELECT"),
        ("DROP TABLE orders", "SQL_NOT_SELECT"),
        ("SELECT id FROM orders; DROP TABLE orders", "SQL_MULTI_STATEMENT"),
        ("SELECT * FROM orders", "SQL_STAR_SELECT"),
        ("SELECT id FROM secrets", "SQL_OBJECT_NOT_ALLOWED"),
        ("SELECT id FROM orders -- comment", "SQL_COMMENT_BLOCKED"),
        ("SELECT email FROM orders", "SQL_EXCLUDED_COLUMN"),
        ("SELECT id FROM orders WHERE id IN (SELECT id FROM orders)", "SQL_SUBQUERY_BLOCKED"),
        ("SELECT id FROM orders WHERE pg_sleep(5) = 1", "SQL_FUNCTION_NOT_ALLOWED"),
    ],
)
def test_guard_blocks_unsafe_sql(allowed_objects, sql, code):
    result = validate_sql(sql, "sqlite", allowed_objects, max_rows=100)
    assert result.ok is False
    assert result.code == code


def test_guard_accepts_bounded_read_only_query(allowed_objects):
    sql = (
        "SELECT c.country AS country, SUM(o.id) AS order_count "
        "FROM orders AS o JOIN customers AS c ON c.id = o.customer_id "
        "WHERE o.status = :status GROUP BY c.country LIMIT 100"
    )
    result = validate_sql(sql, "sqlite", allowed_objects, max_rows=100)
    assert result.ok is True, result.reason
    assert result.code == ""
    assert all(check.passed for check in result.checks)


def test_guard_clamps_oversized_limit(allowed_objects):
    sql = "SELECT id AS id FROM orders LIMIT 10000"
    result = validate_sql(sql, "sqlite", allowed_objects, max_rows=100)
    assert result.ok is True
    assert "LIMIT 100" in result.sql
