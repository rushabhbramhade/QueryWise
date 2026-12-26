"""Data browsing tests: approved objects, row pages, column restrictions and permissions."""

from __future__ import annotations


def objects(client, headers):
    response = client.get("/api/v1/data/objects", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def rows(client, headers, name="customers", **params):
    return client.get(f"/api/v1/data/objects/{name}/rows", headers=headers, params=params)


def test_objects_expose_columns_and_writable_operations(client, owner):
    catalog = {item["name"]: item for item in objects(client, owner)}

    customers = catalog["customers"]
    assert customers["primary_key"] == "id"
    assert {"create", "update", "delete"} <= set(customers["writable_operations"])
    assert {"id", "name", "country", "segment"} <= {column["name"] for column in customers["columns"]}
    assert next(column for column in customers["columns"] if column["name"] == "id")["primary_key"] is True


def test_a_read_only_role_cannot_write_but_can_browse(client, business_user):
    catalog = {item["name"]: item for item in objects(client, business_user)}
    assert catalog["customers"]["writable_operations"] == []
    assert rows(client, business_user).status_code == 200


def test_rows_page_in_order_and_reports_more(client, owner):
    page = rows(client, owner, limit=3)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["object"] == "customers"
    assert len(body["rows"]) == 3
    assert body["has_more"] is True
    assert body["labels"]["name"] == "Name"

    next_page = rows(client, owner, limit=3, offset=3).json()
    first_ids = [row["id"] for row in body["rows"]]
    second_ids = [row["id"] for row in next_page["rows"]]
    assert not set(first_ids) & set(second_ids)
    assert first_ids == sorted(first_ids)


def test_page_past_the_end_is_empty(client, owner):
    body = rows(client, owner, limit=10, offset=10_000).json()
    assert body["rows"] == []
    assert body["has_more"] is False


def test_unknown_or_view_object_is_rejected(client, owner):
    assert rows(client, owner, name="payroll_secrets").status_code == 404
    assert rows(client, owner, name="order_revenue").status_code == 404


def test_another_tenant_browses_its_own_copy(client, owner, other_tenant):
    own_ids = {row["id"] for row in rows(client, owner, limit=100).json()["rows"]}
    other_ids = {row["id"] for row in rows(client, other_tenant, limit=100).json()["rows"]}
    assert own_ids and other_ids
    assert objects(client, other_tenant)
