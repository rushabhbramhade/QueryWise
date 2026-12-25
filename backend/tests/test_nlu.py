"""Model proposals are untrusted: only catalog-grounded output may become an intent."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.db import SessionLocal
from app.engine import nlu
from app.engine.nlu import Proposal, proposal_to_intent, validate_proposal
from app.engine.semantic import load_catalog
from app.llm.base import LLMInvalidOutput
from app.models import DataSource

NOW = datetime(2026, 5, 15, tzinfo=UTC)


@pytest.fixture(scope="module")
def catalog(client):
    # One session for the module: the catalog holds live ORM objects.
    db = SessionLocal()
    try:
        source = db.query(DataSource).first()
        yield load_catalog(db, source.tenant_id, source)
    finally:
        db.close()


def test_catalog_contract_exposes_only_approved_metrics(catalog):
    contract = nlu.catalog_contract(catalog)

    keys = {metric["key"] for metric in contract["metrics"]}
    assert keys == set(catalog.metrics)
    assert all("description" in metric for metric in contract["metrics"])
    assert "secret_ref" not in str(contract)


def test_valid_business_proposal_builds_an_intent(catalog):
    proposal = validate_proposal(
        {
            "intent_type": "business_query",
            "metric": "net_revenue",
            "dimensions": ["country"],
            "filters": [],
            "time_range": "last_month",
            "limit": 5,
        },
        catalog,
        now=NOW,
    )

    intent = proposal_to_intent(proposal, catalog)
    assert intent.metric_key == "net_revenue"
    assert intent.dimensions == ["country"]
    assert intent.time_range.label == "Last month"
    assert intent.limit == 5


def test_unknown_metric_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal({"intent_type": "business_query", "metric": "profit_margin"}, catalog)


def test_dimension_outside_the_metric_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal(
            {"intent_type": "business_query", "metric": "order_count", "dimensions": ["warehouse"]},
            catalog,
        )


def test_filter_value_outside_the_allowlist_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal(
            {
                "intent_type": "business_query",
                "metric": "order_count",
                "filters": [{"field": "status", "value": "deleted"}],
            },
            catalog,
        )


def test_unknown_filter_field_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal(
            {
                "intent_type": "business_query",
                "metric": "order_count",
                "filters": [{"field": "region", "value": "emea"}],
            },
            catalog,
        )


def test_unknown_time_range_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal(
            {"intent_type": "business_query", "metric": "net_revenue", "time_range": "since the beginning"},
            catalog,
        )


def test_limit_outside_range_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal({"intent_type": "business_query", "metric": "net_revenue", "limit": 5000}, catalog)


def test_unknown_intent_type_is_rejected(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal({"intent_type": "run_sql", "metric": "net_revenue"}, catalog)


def test_system_proposal_requires_a_known_question_type(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal({"intent_type": "system_information", "question_type": "anything"}, catalog)

    proposal = validate_proposal(
        {"intent_type": "system_information", "question_type": "database_information"}, catalog
    )
    assert proposal.question_type == "database_information"


def test_ambiguous_proposal_needs_two_catalog_metrics(catalog):
    with pytest.raises(LLMInvalidOutput):
        validate_proposal(
            {"intent_type": "ambiguous", "candidate_metrics": ["net_revenue", "invented_metric"]}, catalog
        )

    proposal = validate_proposal(
        {"intent_type": "ambiguous", "candidate_metrics": ["net_revenue", "gross_sales"]}, catalog
    )
    assert proposal.candidate_metrics == ["net_revenue", "gross_sales"]


def test_sql_in_a_proposal_is_ignored(catalog):
    proposal = validate_proposal(
        {
            "intent_type": "business_query",
            "metric": "order_count",
            "sql": "DROP TABLE orders",
            "dimensions": [],
        },
        catalog,
    )
    intent = proposal_to_intent(proposal, catalog)

    assert "DROP" not in str(intent.model_dump()).upper()


def test_missing_period_falls_back_to_the_workspace_default(catalog):
    proposal = validate_proposal(
        {"intent_type": "business_query", "metric": "net_revenue", "time_range": None}, catalog, now=NOW
    )
    intent = proposal_to_intent(proposal, catalog)

    assert intent.time_range.label == "Last 90 days"
    assert intent.assumptions


def test_default_proposal_is_typed():
    assert Proposal(intent_type="unsupported").metric_key is None
