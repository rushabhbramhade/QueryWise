"""Natural-language change requests: how the assistant finds the record to change.

Every case here starts from a sentence a person would actually type. The engine may preview
the change, ask for the missing detail, or refuse it, but it must never guess a record.
"""

from __future__ import annotations

import time

import pytest
from conftest import ask


def first_row(client, headers, table="customers"):
    response = client.get(f"/api/v1/data/objects/{table}/rows?limit=1", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["rows"][0]


def test_update_by_name_previews_the_named_record(client, owner):
    customer = first_row(client, owner)
    body = ask(client, owner, f"Change {customer['name']}'s segment to enterprise")

    # The demo data repeats names, so either a preview or a disambiguation answer is correct;
    # what matters is that the record was found rather than the table being guessed wrong.
    if body["state"] == "ACTION_REQUIRED":
        assert body["action"]["operation"] == "update"
        assert body["action"]["object_name"] == "customers"
        client.post(f"/api/v1/actions/{body['action']['id']}/cancel", headers=owner)
    else:
        assert body["state"] == "DELIVERED"
        assert "records match that description" in body["answer"]


def test_delete_by_name_previews_or_asks_which_record(client, owner):
    customer = first_row(client, owner)
    body = ask(client, owner, f"Delete the customer named {customer['name']}")

    assert body["state"] in {"ACTION_REQUIRED", "DELIVERED"}
    if body["state"] == "ACTION_REQUIRED":
        assert body["action"]["operation"] == "delete"
        client.post(f"/api/v1/actions/{body['action']['id']}/cancel", headers=owner)
    else:
        assert "records match that description" in body["answer"]


def test_update_by_id_and_field_of_record_phrase(client, owner):
    customer = first_row(client, owner)
    body = ask(client, owner, f"Update the country of customer {customer['id']} to Spain")

    assert body["state"] == "ACTION_REQUIRED"
    action = body["action"]
    assert action["operation"] == "update"
    assert action["key"] == {"id": str(customer["id"])}
    assert [change["field"] for change in action["changes"]] == ["country"]
    client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)


def test_create_with_price_phrase_captures_the_amount(client, owner):
    body = ask(client, owner, "Add a product named Widget priced at 9.99")

    if body["state"] == "ACTION_REQUIRED":
        action = body["action"]
        assert action["operation"] == "create"
        assert action["object_name"] == "products"
        fields = {change["field"]: change["after"] for change in action["changes"]}
        assert fields["name"] == "Widget"
        assert float(fields["unit_price"]) == pytest.approx(9.99)
        client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)
    else:
        # A product also needs a category, so asking for it is a correct outcome.
        assert body["state"] == "CLARIFICATION_REQUIRED"


def test_unknown_named_record_changes_nothing(client, owner):
    body = ask(client, owner, "Change Nobody Atall's segment to enterprise")

    assert body["state"] == "DELIVERED"
    assert body["action"] is None
    assert "Nothing was changed" in body["answer"]


def test_bulk_change_without_a_record_is_still_refused(client, owner):
    body = ask(client, owner, "Delete all cancelled orders")

    assert body["state"] == "DENIED"
    assert body["action"] is None
    assert "one record at a time" in body["answer"].lower()


def test_named_update_writes_only_after_confirmation(client, owner):
    """The full governed path: preview, token, confirm, verify."""
    customer = first_row(client, owner)
    target = "consumer" if customer["segment"] != "consumer" else "enterprise"
    body = ask(client, owner, f"Update customer {customer['id']} segment to {target}")
    assert body["state"] == "ACTION_REQUIRED", body["answer"]

    action_id = body["action"]["id"]
    token = client.get(f"/api/v1/actions/{action_id}/token", headers=owner).json()["token"]
    confirmed = client.post(
        f"/api/v1/actions/{action_id}/confirm", json={"token": token}, headers=owner
    )

    assert confirmed.status_code == 200, confirmed.text
    payload = confirmed.json()
    assert payload["status"] == "EXECUTED"
    assert payload["affected_rows"] == 1
    assert payload["verified"] is True


def test_free_text_clarification_keeps_the_original_request(client, owner):
    """Answering "category is hardware" must extend the create, not start a new question."""
    body = ask(client, owner, "Add a product named Widget priced at 9.99")
    if body["state"] != "CLARIFICATION_REQUIRED":
        pytest.skip("this workspace accepted the create without a clarification")

    answered = client.post(
        f"/api/v1/queries/{body['id']}/clarifications",
        json={"free_text": "category is hardware"},
        headers=owner,
    )
    assert answered.status_code == 200, answered.text
    follow_up = answered.json()
    assert "Widget" in follow_up["question"]
    assert "category=hardware" in follow_up["question"]

    for _ in range(100):
        current = client.get(f"/api/v1/queries/{follow_up['id']}", headers=owner).json()
        if current["state"] not in {"RECEIVED", "INTERPRETING", "PLANNING", "EXECUTING", "VALIDATING", "SUMMARIZING"}:
            break
        time.sleep(0.1)

    assert current["state"] == "ACTION_REQUIRED", current["answer"]
    fields = {change["field"]: change["after"] for change in current["action"]["changes"]}
    assert fields["name"] == "Widget"
    assert fields["category"] == "hardware"
    client.post(f"/api/v1/actions/{current['action']['id']}/cancel", headers=owner)


def test_rename_by_id_uses_the_name_field(client, owner):
    product = first_row(client, owner, "products")
    body = ask(client, owner, f"Rename product {product['id']} to Super Widget")

    assert body["state"] == "ACTION_REQUIRED", body["answer"]
    action = body["action"]
    assert action["operation"] == "update"
    assert action["object_name"] == "products"
    changes = {change["field"]: change["after"] for change in action["changes"]}
    assert changes["name"] == "Super Widget"
    client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)


def test_create_without_the_word_named_still_reads_the_record_name(client, owner):
    body = ask(
        client,
        owner,
        "Create a customer Ada Lovelace, email ada@x.test, country France, segment enterprise",
    )

    assert body["state"] == "ACTION_REQUIRED", body["answer"]
    action = body["action"]
    assert action["operation"] == "create"
    changes = {change["field"]: change["after"] for change in action["changes"]}
    assert changes["name"] == "Ada Lovelace"
    assert changes["country"] == "France"
    client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)


def test_child_record_reads_the_parent_key(client, owner):
    body = ask(client, owner, "Add a refund of 25.50 for order 30")

    assert body["state"] == "ACTION_REQUIRED", body["answer"]
    action = body["action"]
    assert action["object_name"] == "refunds"
    changes = {change["field"]: change["after"] for change in action["changes"]}
    assert float(changes["amount"]) == pytest.approx(25.50)
    assert str(changes["order_id"]) == "30"
    client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)


@pytest.mark.parametrize(
    "question",
    [
        "rename the customers to store_customer",
        "rename customers to clients",
        "rename the customers table to store_customer",
        "rename the orders to purchases",
        "add a column to customers",
        "drop the customers table",
    ],
)
def test_structure_changes_are_refused_as_structure_changes(client, owner, question):
    """A table or column change is not a record change, so it must not read like one."""
    body = ask(client, owner, question)

    assert body["state"] == "DENIED"
    assert body["decision"] == "DENIED"
    assert body["action"] is None
    assert "one record at a time" not in body["answer"]
    assert "structure" in body["answer"].lower()


def test_renaming_a_record_is_still_allowed(client, owner):
    product = first_row(client, owner, "products")
    body = ask(client, owner, f"Rename product {product['id']} to Super Widget")

    assert body["state"] == "ACTION_REQUIRED", body["answer"]
    assert body["action"]["object_name"] == "products"
    client.post(f"/api/v1/actions/{body['action']['id']}/cancel", headers=owner)


def test_adding_a_record_to_a_named_table_is_not_a_structure_change(client, owner):
    body = ask(client, owner, "Add a new customer to the customers table")

    assert body["state"] != "DENIED", body["answer"]
