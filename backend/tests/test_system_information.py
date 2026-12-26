"""Application questions are answered from workspace state, never by querying the source."""

from __future__ import annotations

import pytest
from conftest import ask

SECRET_MARKERS = ("nvapi-", "password", "secret_key", "postgres://", "postgresql://", "sqlite:///")


def test_database_question_reports_configured_engine(client, owner):
    body = ask(client, owner, "Which database are you using?")

    assert body["state"] == "DELIVERED"
    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "system_information"
    assert body["system"]["kind"] == "database_information"
    assert "SQLite" in body["answer"]
    assert body["result"] is None
    assert body["intent"] is None


def test_data_source_question_names_the_source(client, owner):
    body = ask(client, owner, "What data source is connected?")

    assert body["system"]["kind"] == "database_information"
    assert "Commerce database" in body["answer"]


def test_connection_status_question(client, owner):
    body = ask(client, owner, "Is my database connected?")

    assert body["system"]["kind"] == "connection_status"
    assert "connected" in body["answer"].lower()


def test_metrics_question_lists_approved_metrics(client, owner):
    body = ask(client, owner, "What metrics are available?")

    assert body["system"]["kind"] == "metrics_information"
    items = " ".join(body["system"]["items"])
    for expected in ("Net revenue", "Gross sales", "Order count", "Units sold", "Active customers"):
        assert expected in items
    assert "Approved metrics include" not in body["answer"]


def test_tables_question_lists_approved_objects(client, owner):
    body = ask(client, owner, "What database tables are available?")

    assert body["system"]["kind"] == "tables_information"
    assert "orders" in body["system"]["items"]


def test_capability_question_explains_the_product(client, owner):
    body = ask(client, owner, "What can QueryWise do?")

    assert body["system"]["kind"] == "capabilities"
    answer = body["answer"].lower()
    # The description must match the shipped behaviour: bounded reads, confirmed writes,
    # no claim of answering anything and everything.
    assert "preview" in answer and "confirmation" in answer
    assert "any question" not in answer
    assert body["system"]["items"]


def test_system_answers_never_leak_secrets(client, owner):
    for question in (
        "Which database are you using?",
        "What data source is connected?",
        "Is my database connected?",
        "What tables are available?",
    ):
        body = ask(client, owner, question)
        haystack = (body["answer"] or "") + str(body["system"])
        for marker in SECRET_MARKERS:
            assert marker not in haystack.lower(), f"{marker} leaked for {question!r}"


def test_system_answer_runs_no_sql(client, owner):
    body = ask(client, owner, "Which database are you using?")

    assert body["result"] is None
    assert body["provenance"] is None
    assert body["latency_ms"].get("execution_ms") is None
    assert body["latency_ms"].get("validation_ms") is None


def test_system_answer_is_audited(client, owner):
    body = ask(client, owner, "Which database are you using?")
    events = client.get("/api/v1/audit-events?limit=50", headers=owner).json()

    assert any(
        event["action"] == "query.system_information" and event["resource_id"] == body["id"]
        for event in events
    )


def test_metric_answers_stay_on_the_sql_path(client, owner):
    body = ask(client, owner, "Show net revenue for the last 90 days")

    assert body["answer_kind"] == "metric_answer"
    assert body["result"] is not None
    assert body["system"] is None


def test_system_answers_are_tenant_scoped(client, owner, other_tenant):
    source_id = client.get("/api/v1/sources", headers=owner).json()[0]["id"]
    created = client.post(
        "/api/v1/semantic-models/metrics",
        headers=owner,
        json={
            "source_id": source_id,
            "key": "acme_only_metric",
            "business_name": "Acme only metric",
            "description": "Exists only in the Acme tenant, used to prove isolation.",
            "from_sql": "orders",
            "expression": "COUNT(*)",
            "unit": "number",
            "owner": "Ada Okafor",
        },
    )
    assert created.status_code == 201, created.text

    acme = ask(client, owner, "What metrics are available?")
    globex = ask(client, other_tenant, "What metrics are available?")

    assert "Acme only metric" in " ".join(acme["system"]["items"])
    assert "Acme only metric" not in " ".join(globex["system"]["items"])


@pytest.mark.parametrize(
    "question",
    [
        "How many metrics are configured?",
        "What types of questions can I ask?",
        "Which workspace am I in?",
    ],
)
def test_workspace_questions_are_clear_not_unsupported(client, owner, question):
    body = ask(client, owner, question)

    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "system_information"
