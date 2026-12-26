"""Write-side guard and API-level CRUD tests.

The read guard is covered in test_guard.py. These tests cover the write guard
(validate_write_sql), the catalog CRUD endpoints and saved reports.
"""

from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.engine.guard import validate_write_sql
from app.engine.semantic import load_catalog


@pytest.fixture(scope="module")
def catalog(client):
    from app.models import DataSource

    db = SessionLocal()
    try:
        source = db.query(DataSource).filter(DataSource.status == "connected").first()
        yield load_catalog(db, source.tenant_id, source)
    finally:
        db.close()


def write(sql, catalog, dialect="sqlite", max_bytes=20_000):
    return validate_write_sql(sql, dialect=dialect, allowed_objects=catalog.objects, max_bytes=max_bytes)


def test_insert_is_allowed_with_parameters(catalog):
    result = write(
        'INSERT INTO "customers" ("name", "country", "segment") VALUES (:name, :country, :segment)',
        catalog,
    )

    assert result.ok is True
    assert '"customers"' in result.sql


def test_update_requires_a_primary_key_predicate(catalog):
    allowed = write('UPDATE "customers" SET "country" = :c WHERE "id" = :id', catalog)
    assert allowed.ok is True

    refused = write('UPDATE "customers" SET "country" = :c', catalog)
    assert refused.ok is False
    assert refused.code == "SQL_WHERE_REQUIRED"

    non_key = write('UPDATE "customers" SET "country" = :c WHERE "name" = :n', catalog)
    assert non_key.ok is False
    assert non_key.code == "SQL_PREDICATE_NOT_KEY"


def test_delete_requires_a_primary_key_predicate(catalog):
    assert write('DELETE FROM "customers" WHERE "id" = :id', catalog).ok is True

    refused = write('DELETE FROM "customers" WHERE "country" = :c', catalog)
    assert refused.ok is False
    assert refused.code == "SQL_PREDICATE_NOT_KEY"


def test_literal_values_are_refused(catalog):
    result = write('DELETE FROM "customers" WHERE "id" = 5', catalog)

    assert result.ok is False
    assert result.code == "SQL_PREDICATE_INVALID"

    literal_update = write('UPDATE "customers" SET "country" = \'Spain\' WHERE "id" = :id', catalog)
    assert literal_update.ok is False
    assert literal_update.code == "SQL_LITERAL_BLOCKED"


def test_primary_key_cannot_be_updated(catalog):
    result = write('UPDATE "customers" SET "id" = :new WHERE "id" = :old', catalog)

    assert result.ok is False
    assert result.code == "SQL_KEY_IMMUTABLE"


def test_excluded_column_is_not_writable(catalog):
    result = write('UPDATE "customers" SET "email" = :e WHERE "id" = :id', catalog)

    assert result.ok is False
    assert result.code == "SQL_COLUMN_NOT_ALLOWED"


@pytest.mark.parametrize(
    "sql",
    [
        'DROP TABLE "customers"',
        'ALTER TABLE "customers" ADD COLUMN "x" TEXT',
        'CREATE TABLE "evil" (id INTEGER)',
        'TRUNCATE TABLE "customers"',
    ],
)
def test_structural_statements_are_refused(catalog, sql):
    result = write(sql, catalog)

    assert result.ok is False
    assert result.code in {"SQL_NOT_WRITE", "SQL_DDL_BLOCKED"}


@pytest.mark.parametrize(
    "sql",
    [
        'INSERT INTO "customers" ("name") VALUES (:name); DROP TABLE "customers"',
        'DELETE FROM "customers" WHERE "id" = :id; DELETE FROM "orders" WHERE "id" = :id2',
    ],
)
def test_multiple_statements_are_refused(catalog, sql):
    result = write(sql, catalog)

    assert result.ok is False
    assert result.code == "SQL_MULTI_STATEMENT"


def test_unapproved_table_is_refused(catalog):
    result = write('INSERT INTO "secrets" ("value") VALUES (:v)', catalog)

    assert result.ok is False
    assert result.code == "SQL_OBJECT_NOT_ALLOWED"


def test_views_are_read_only(catalog):
    result = write('DELETE FROM "order_revenue" WHERE "order_id" = :id', catalog)

    assert result.ok is False
    assert result.code == "SQL_OBJECT_READ_ONLY"


def test_subquery_and_or_predicates_are_refused(catalog):
    subquery = write(
        'DELETE FROM "customers" WHERE "id" = (SELECT "customer_id" FROM "orders" LIMIT 1)', catalog
    )
    assert subquery.ok is False
    assert subquery.code in {"SQL_SUBQUERY_BLOCKED", "SQL_PREDICATE_INVALID"}

    or_predicate = write('DELETE FROM "customers" WHERE "id" = :a OR "id" = :b', catalog)
    assert or_predicate.ok is False
    assert or_predicate.code in {"SQL_OR_BLOCKED", "SQL_PREDICATE_INVALID"}


def test_oversized_statement_is_refused(catalog):
    sql = 'UPDATE "customers" SET "country" = :c WHERE "id" = :id' + " " * 30_000
    result = write(sql, catalog, max_bytes=20_000)

    assert result.ok is False
    assert result.code == "SQL_TOO_LARGE"


def test_sql_comments_are_refused(catalog):
    result = write('DELETE FROM "customers" WHERE "id" = :id -- and everything else', catalog)

    assert result.ok is False
    assert result.code == "SQL_COMMENT_BLOCKED"


# --- catalog CRUD -----------------------------------------------------------


def test_glossary_create_update_delete(client, owner):
    created = client.post(
        "/api/v1/semantic-models/glossary",
        json={
            "term": "Repeat buyer",
            "synonyms": ["returning buyer"],
            "description": "A customer with more than one paid order in the period.",
            "metric_key": "active_customers",
        },
        headers=owner,
    )
    assert created.status_code == 201, created.text
    term = created.json()
    assert term["status"] == "draft"

    duplicate = client.post(
        "/api/v1/semantic-models/glossary",
        json={"term": "Repeat buyer", "description": "Another definition entirely."},
        headers=owner,
    )
    assert duplicate.status_code == 409

    updated = client.patch(
        f"/api/v1/semantic-models/glossary/{term['id']}",
        json={"description": "A customer with two or more paid orders in the period."},
        headers=owner,
    )
    assert updated.status_code == 200
    assert "two or more" in updated.json()["description"]

    approved = client.patch(
        f"/api/v1/semantic-models/glossary/{term['id']}/status",
        json={"status": "approved"},
        headers=owner,
    )
    assert approved.status_code == 200

    refused = client.delete(f"/api/v1/semantic-models/glossary/{term['id']}", headers=owner)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "TERM_APPROVED"

    archived = client.patch(
        f"/api/v1/semantic-models/glossary/{term['id']}/status",
        json={"status": "retired"},
        headers=owner,
    )
    assert archived.status_code == 200

    deleted = client.delete(f"/api/v1/semantic-models/glossary/{term['id']}", headers=owner)
    assert deleted.status_code == 204


def test_relationship_create_validates_scope(client, owner):
    sources = client.get("/api/v1/sources", headers=owner).json()
    source_id = next(source["id"] for source in sources if source["status"] == "connected")

    good = client.post(
        "/api/v1/semantic-models/relationships",
        json={
            "source_id": source_id,
            "left_object": "orders",
            "left_column": "id",
            "right_object": "order_items",
            "right_column": "order_id",
            "cardinality": "one_to_many",
        },
        headers=owner,
    )
    assert good.status_code == 201, good.text
    relationship = good.json()
    assert relationship["approval_status"] == "draft"
    assert relationship["origin"] == "declared"

    duplicate = client.post(
        "/api/v1/semantic-models/relationships",
        json={
            "source_id": source_id,
            "left_object": "orders",
            "left_column": "id",
            "right_object": "order_items",
            "right_column": "order_id",
        },
        headers=owner,
    )
    assert duplicate.status_code == 409

    bad_table = client.post(
        "/api/v1/semantic-models/relationships",
        json={
            "source_id": source_id,
            "left_object": "payroll",
            "left_column": "id",
            "right_object": "products",
            "right_column": "id",
        },
        headers=owner,
    )
    assert bad_table.status_code == 400
    assert bad_table.json()["detail"]["code"] == "OBJECT_NOT_IN_SCOPE"

    bad_column = client.post(
        "/api/v1/semantic-models/relationships",
        json={
            "source_id": source_id,
            "left_object": "order_items",
            "left_column": "nope",
            "right_object": "products",
            "right_column": "id",
        },
        headers=owner,
    )
    assert bad_column.status_code == 400
    assert bad_column.json()["detail"]["code"] == "COLUMN_NOT_IN_SCOPE"

    removed = client.delete(f"/api/v1/semantic-models/relationships/{relationship['id']}", headers=owner)
    assert removed.status_code == 204


def test_metric_edit_bumps_version_and_delete_requires_deprecation(client, owner):
    metrics = client.get("/api/v1/semantic-models", headers=owner).json()["metrics"]
    approved = next(metric for metric in metrics if metric["status"] == "approved")
    before = approved["version"]

    edited = client.patch(
        f"/api/v1/semantic-models/metrics/{approved['id']}",
        json={"description": "Refined definition that is long enough to pass validation."},
        headers=owner,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == before + 1

    refused = client.delete(f"/api/v1/semantic-models/metrics/{approved['id']}", headers=owner)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "METRIC_APPROVED"


def test_catalog_writes_need_manage_catalog(client, business_user):
    response = client.post(
        "/api/v1/semantic-models/glossary",
        json={"term": "Nope term", "description": "Business users cannot change the catalog."},
        headers=business_user,
    )
    assert response.status_code == 403


# --- saved reports ---------------------------------------------------------


def test_saved_report_lifecycle(client, owner):
    answer = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Show all customers"},
        headers=owner,
    ).json()

    created = client.post(
        "/api/v1/reports",
        json={"query_id": answer["id"], "title": "All customers", "description": "Full customer list."},
        headers=owner,
    )
    assert created.status_code == 201, created.text
    report = created.json()
    assert report["row_count"] == answer["result"]["row_count"]
    assert report["answer_kind"] == "records"

    duplicate = client.post(
        "/api/v1/reports",
        json={"query_id": answer["id"], "title": "All customers again"},
        headers=owner,
    )
    assert duplicate.status_code == 409

    listed = client.get("/api/v1/reports", headers=owner).json()
    assert any(item["id"] == report["id"] for item in listed)

    renamed = client.patch(f"/api/v1/reports/{report['id']}", json={"title": "Customer base"}, headers=owner)
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Customer base"

    deleted = client.delete(f"/api/v1/reports/{report['id']}", headers=owner)
    assert deleted.status_code == 204


def test_report_cannot_point_at_a_clarification(client, owner):
    ambiguous = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Show me all records"},
        headers=owner,
    ).json()
    assert ambiguous["state"] == "CLARIFICATION_REQUIRED"

    response = client.post(
        "/api/v1/reports",
        json={"query_id": ambiguous["id"], "title": "Should not save"},
        headers=owner,
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "QUERY_NOT_SAVEABLE"


def test_reports_are_tenant_scoped(client, owner, other_tenant):
    answer = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Count all customers"},
        headers=owner,
    ).json()
    report = client.post(
        "/api/v1/reports",
        json={"query_id": answer["id"], "title": "Customer count"},
        headers=owner,
    ).json()

    listed = client.get("/api/v1/reports", headers=other_tenant).json()
    assert all(item["id"] != report["id"] for item in listed)

    fetched = client.delete(f"/api/v1/reports/{report['id']}", headers=other_tenant)
    assert fetched.status_code == 404

    client.delete(f"/api/v1/reports/{report['id']}", headers=owner)
