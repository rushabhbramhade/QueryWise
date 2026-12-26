"""The five decision classes must stay distinguishable and grounded."""

from __future__ import annotations

import pytest
from conftest import ask


@pytest.mark.parametrize(
    "question, fragment",
    [
        ("What is our profit?", "cost of goods"),
        ("What is our customer lifetime value?", "lifetime value"),
        ("What is our churn rate?", "subscription history"),
    ],
)
def test_missing_business_concepts_are_unsupported(client, owner, question, fragment):
    body = ask(client, owner, question)

    assert body["decision"] == "UNSUPPORTED"
    assert body["state"] == "UNSUPPORTED"
    assert fragment in body["answer"].lower()
    assert body["result"] is None


@pytest.mark.parametrize(
    "question, fragment",
    [
        ("Predict next year's revenue.", "forecast"),
        ("Forecast next quarter sales", "forecast"),
        ("Alert me when revenue drops", "alerts"),
        ("Email me this report every week", "scheduled"),
        ("Create a dashboard for revenue", "dashboard"),
    ],
)
def test_missing_capabilities_are_not_supported(client, owner, question, fragment):
    body = ask(client, owner, question)

    assert body["decision"] == "NOT_SUPPORTED"
    assert body["state"] == "NOT_SUPPORTED"
    assert fragment in body["answer"].lower()


def test_unsupported_and_not_supported_are_distinct(client, owner):
    unsupported = ask(client, owner, "What is our profit margin?")
    not_supported = ask(client, owner, "Predict next year's revenue.")

    assert unsupported["decision"] == "UNSUPPORTED"
    assert not_supported["decision"] == "NOT_SUPPORTED"
    assert unsupported["answer"] != not_supported["answer"]


@pytest.mark.parametrize(
    "question, fragment",
    [
        ("Show me restricted payroll information.", "payroll"),
        ("Delete all cancelled orders", "one record at a time"),
        ("Show me staff salaries", "payroll"),
        ("Update the orders table", "never changes database structure"),
    ],
)
def test_policy_violations_are_denied(client, owner, question, fragment):
    body = ask(client, owner, question)

    assert body["decision"] == "DENIED"
    assert body["state"] == "DENIED"
    assert fragment in body["answer"].lower()
    assert body["result"] is None


@pytest.mark.parametrize(
    "question, metric",
    [
        ("Show net revenue last month", "net_revenue"),
        ("How many orders were received?", "order_count"),
        ("Show gross sales by country", "gross_sales"),
        ("What is our average order value?", "average_order_value"),
    ],
)
def test_business_questions_reach_the_metric_pipeline(client, owner, question, metric):
    body = ask(client, owner, question)

    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "metric_answer"
    assert body["provenance"]["metric_key"] == metric
    assert body["result"]["rows"]


def test_shared_wording_asks_for_clarification(client, owner):
    # "sales" is a synonym of both gross and net revenue, so the engine must ask.
    body = ask(client, owner, "Show sales by country")

    assert body["decision"] == "AMBIGUOUS"
    assert body["result"] is None


def test_unsupported_does_not_dump_the_whole_catalog(client, owner):
    body = ask(client, owner, "What is our churn rate?")

    assert "Refund amount" not in body["answer"]
    assert "Units sold" not in body["answer"]


def test_ambiguous_question_asks_for_clarification(client, owner):
    body = ask(client, owner, "What was revenue last month?")

    assert body["decision"] == "AMBIGUOUS"
    assert body["state"] == "CLARIFICATION_REQUIRED"
    assert body["clarification"]["prompt"]
    labels = {option["label"] for option in body["clarification"]["options"]}
    assert {"Gross sales", "Net revenue"} <= labels


def test_not_supported_questions_are_audited(client, owner):
    body = ask(client, owner, "Predict next year's revenue.")
    events = client.get("/api/v1/audit-events?limit=50", headers=owner).json()

    assert any(
        event["action"] == "query.not_supported" and event["resource_id"] == body["id"]
        for event in events
    )
