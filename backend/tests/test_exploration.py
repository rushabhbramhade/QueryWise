"""Exploration answers: records, filters, aggregates, joins, help and conversation.

Every test asserts the answer is grounded in an executed query or in workspace configuration,
and that the row/object limits and approvals are respected.
"""

from __future__ import annotations

import pytest


def ask(client, headers, question, conversation_id=None):
    payload = {"question": question}
    if conversation_id:
        payload["conversation_id"] = conversation_id
    response = client.post("/api/v1/queries?wait=true", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    "question, expected_kind",
    [
        ("Show all customers", "records"),
        ("Show the first 5 orders", "records"),
        ("Show all tuples from products", "records"),
        ("Show pending orders", "records"),
        ("Find customers from Germany", "records"),
        ("Count all customers", "aggregate"),
        ("How many products do we have?", "aggregate"),
    ],
)
def test_record_questions_return_rows(client, owner, question, expected_kind):
    body = ask(client, owner, question)

    assert body["decision"] == "CLEAR"
    assert body["state"] == "DELIVERED"
    assert body["answer_kind"] == expected_kind
    assert body["result"] is not None
    assert body["result"]["row_count"] >= 1
    assert body["result"]["columns"]
    assert body["records"]["object_name"]
    assert body["provenance"]["object_name"] == body["records"]["object_name"]
    assert body["provenance"]["validation_status"] == "passed"


def test_record_limit_is_bounded_and_reported(client, owner):
    body = ask(client, owner, "Show the first 3 orders")

    assert body["records"]["limit"] == 3
    assert body["result"]["row_count"] == 3
    assert "3 orders" in body["answer"]


def test_filters_are_applied_and_disclosed(client, owner):
    body = ask(client, owner, "Show customers from Germany")

    filters = body["records"]["filters"]
    assert filters and filters[0]["value"].lower() == "germany"
    rows = body["result"]["rows"]
    assert rows
    assert all("germany" in str(row.get(filters[0]["column"], "")).lower() for row in rows)


def test_aggregate_answers_one_number(client, owner):
    body = ask(client, owner, "Count all customers")

    assert body["records"]["is_aggregate"] is True
    assert len(body["result"]["rows"]) == 1
    value = list(body["result"]["rows"][0].values())[0]
    assert isinstance(value, int) and value > 0


def test_grouped_aggregate(client, owner):
    body = ask(client, owner, "How many products by category?")

    assert body["answer_kind"] == "aggregate"
    assert body["records"]["group_by"] == ["category"]
    assert len(body["result"]["rows"]) > 1


def test_join_uses_an_approved_relationship(client, owner):
    body = ask(client, owner, "Show customers with their orders")

    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "relationship"
    assert body["records"]["join_object"] == "orders"
    assert body["result"]["row_count"] > 0


def test_unapproved_table_is_not_read(client, owner):
    body = ask(client, owner, "Show all audit logs")

    assert body["result"] is None
    assert body["decision"] in {"UNSUPPORTED", "DENIED"}


def test_table_clarification_when_no_table_named(client, owner):
    body = ask(client, owner, "Show me all records")

    assert body["decision"] == "AMBIGUOUS"
    assert body["state"] == "CLARIFICATION_REQUIRED"
    assert body["clarification"]["options"]
    assert body["result"] is None


def test_clarified_table_completes_the_request(client, owner):
    first = ask(client, owner, "Show me all records")
    option = next(
        item for item in first["clarification"]["options"] if item["id"] == "customers"
    )
    response = client.post(
        f"/api/v1/queries/{first['id']}/clarifications",
        json={"option_id": option["id"]},
        headers=owner,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "DELIVERED"
    assert body["result"]["row_count"] >= 1
    assert body["records"]["object_name"] == "customers"


def test_schema_explanation_lists_columns_without_querying(client, owner):
    body = ask(client, owner, "Explain the structure of the customers table")

    assert body["answer_kind"] == "system_information"
    assert body["system"]["kind"] == "table_schema"
    assert body["result"] is None
    assert any("country" in item for item in body["system"]["items"])
    # Contact columns are excluded from the workspace, and the answer says so instead of hiding it.
    assert any("excluded" in fact["label"].lower() for fact in body["system"]["facts"])


def test_database_structure_overview(client, owner):
    body = ask(client, owner, "Explain the structure of my database")

    assert body["system"]["kind"] == "schema_overview"
    assert "customers" in body["answer"].lower()


def test_relationship_question_lists_approved_joins(client, owner):
    body = ask(client, owner, "What relationships are approved?")

    assert body["system"]["kind"] == "relationships_information"
    assert body["system"]["items"]


@pytest.mark.parametrize(
    "question, topic",
    [
        ("How do I connect PostgreSQL?", "Connecting a PostgreSQL database"),
        ("How do I import an Excel file?", "Importing a CSV or XLSX file"),
        ("How do I create a report?", "Saving a question as a report"),
        ("How does the clarification engine work?", "How clarification works"),
        ("How do permissions work?", "Managing roles and access"),
    ],
)
def test_help_questions_answer_from_the_catalogue(client, owner, question, topic):
    body = ask(client, owner, question)

    assert body["answer_kind"] == "system_information"
    assert body["system"]["kind"] == "help"
    assert body["system"]["title"] == topic
    assert body["result"] is None


def test_help_answer_does_not_promise_unbuilt_features(client, owner):
    body = ask(client, owner, "How do I import an Excel file?")

    joined = " ".join(body["system"]["items"]).lower()
    assert "pdf" not in joined
    assert body["system"]["facts"]


@pytest.mark.parametrize("question", ["Hello", "Thanks!", "Hi there"])
def test_greetings_are_conversation_not_unsupported(client, owner, question):
    body = ask(client, owner, question)

    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "conversation"
    assert body["result"] is None


def test_records_answer_carries_sql_hash_and_row_cap(client, owner):
    body = ask(client, owner, "Show all products")
    sql = body["provenance"]["sql"]

    assert sql and sql.lower().startswith("select")
    assert "limit" in sql.lower()
    assert body["provenance"]["sql_redacted"] is False


def test_records_sql_is_hidden_from_business_users(client, business_user):
    body = ask(client, business_user, "Show all products")

    assert body["result"]["row_count"] >= 1
    assert body["provenance"]["sql"] is None
    assert body["provenance"]["sql_redacted"] is True


def test_unsupported_relationship_is_explained(client, owner, relationships_restored):
    """A join between tables with no approved relationship must be refused, not guessed."""
    from app.models import Relationship

    for relationship in relationships_restored.query(Relationship).all():
        relationship.approval_status = "rejected"
    relationships_restored.commit()

    body = ask(client, owner, "Show customers with their orders")

    assert body["decision"] == "UNSUPPORTED"
    assert "relationship" in body["answer"].lower()
    assert body["result"] is None
