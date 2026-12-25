"""The model is an optional interpreter, never an authority. These tests pin that down."""

from __future__ import annotations

import pytest

from app.engine import orchestrator
from app.llm.base import Completion, LLMAuthError, LLMTimeout, LLMUnavailable
from conftest import ask

UNMAPPED = "How much did we take in during the last month?"


class FakeProvider:
    """Stands in for NVIDIA; records whether it was consulted."""

    name = "nvidia"
    model = "nvidia/nemotron-3.5-super-vl-120b-a12b"

    def __init__(self, payload: dict | None = None, error: Exception | None = None) -> None:
        self.payload = payload or {}
        self.error = error
        self.calls = 0

    async def complete_json(self, *, system: str, user: str, max_tokens: int = 700) -> Completion:
        self.calls += 1
        if self.error:
            raise self.error
        return Completion(payload=self.payload, model=self.model, latency_ms=5)


def _install(monkeypatch, provider: FakeProvider) -> FakeProvider:
    monkeypatch.setattr(orchestrator, "build_provider", lambda settings: provider)
    return provider


def test_valid_model_proposal_runs_through_the_normal_pipeline(client, owner, monkeypatch):
    provider = _install(
        monkeypatch,
        FakeProvider(
            {
                "intent_type": "business_query",
                "metric": "net_revenue",
                "dimensions": [],
                "filters": [],
                "time_range": "last_month",
                "limit": None,
                "reason": "money taken maps to net revenue",
            }
        ),
    )

    body = ask(client, owner, UNMAPPED)

    assert provider.calls == 1
    assert body["decision"] == "CLEAR"
    assert body["provenance"]["metric_key"] == "net_revenue"
    assert body["provenance"]["model_name"] == provider.model
    assert body["provenance"]["model_status"] == "ok"
    assert body["result"]["rows"]
    # The generated SQL is still produced by the planner and checked by the guard.
    assert body["provenance"]["validation_status"] == "passed"


def test_invented_metric_is_rejected_and_falls_back(client, owner, monkeypatch):
    provider = _install(
        monkeypatch,
        FakeProvider(
            {
                "intent_type": "business_query",
                "metric": "profit_margin",
                "dimensions": ["warehouse"],
                "time_range": "last_month",
            }
        ),
    )

    body = ask(client, owner, UNMAPPED)

    assert provider.calls == 1
    assert body["decision"] == "UNSUPPORTED"
    assert body["result"] is None


def test_model_cannot_widen_dimensions(client, owner, monkeypatch):
    _install(
        monkeypatch,
        FakeProvider(
            {
                "intent_type": "business_query",
                "metric": "order_count",
                "dimensions": ["warehouse"],
                "time_range": "last_month",
            }
        ),
    )

    body = ask(client, owner, UNMAPPED)

    assert body["decision"] == "UNSUPPORTED"


def test_model_cannot_mark_a_policy_question_clear(client, owner, monkeypatch):
    provider = _install(
        monkeypatch,
        FakeProvider({"intent_type": "business_query", "metric": "order_count", "dimensions": []}),
    )

    body = ask(client, owner, "Show me restricted payroll information.")

    assert body["decision"] == "DENIED"
    assert provider.calls == 0, "denials are decided before any model call"


def test_model_can_classify_a_workspace_question(client, owner, monkeypatch):
    _install(
        monkeypatch,
        FakeProvider({"intent_type": "system_information", "question_type": "database_information"}),
    )

    body = ask(client, owner, "What sits underneath your answers?")

    assert body["decision"] == "CLEAR"
    assert body["answer_kind"] == "system_information"
    assert body["system"]["kind"] == "database_information"


def test_model_ambiguity_becomes_a_clarification(client, owner, monkeypatch):
    _install(
        monkeypatch,
        FakeProvider(
            {
                "intent_type": "ambiguous",
                "candidate_metrics": ["net_revenue", "gross_sales"],
                "clarification": "Do you mean net or gross?",
            }
        ),
    )

    body = ask(client, owner, UNMAPPED)

    assert body["state"] == "CLARIFICATION_REQUIRED"
    labels = {option["label"] for option in body["clarification"]["options"]}
    assert labels == {"Net revenue", "Gross sales"}


def test_model_reported_capability_gap_is_not_supported(client, owner, monkeypatch):
    _install(monkeypatch, FakeProvider({"intent_type": "not_supported", "reason": "needs a scheduler"}))

    body = ask(client, owner, UNMAPPED)

    assert body["decision"] == "NOT_SUPPORTED"
    assert body["result"] is None


@pytest.mark.parametrize(
    "error",
    [
        LLMTimeout("The language model did not respond in time."),
        LLMAuthError("The language model rejected the configured credentials."),
        LLMUnavailable("The language model is unreachable right now."),
    ],
)
def test_provider_failures_degrade_to_the_rules_engine(client, owner, monkeypatch, error):
    _install(monkeypatch, FakeProvider(error=error))

    body = ask(client, owner, UNMAPPED)

    assert body["decision"] == "UNSUPPORTED"
    assert body["state"] == "UNSUPPORTED"
    assert body["result"] is None
    assert body["provenance"] is None


def test_unconfigured_provider_keeps_rules_only_behaviour(client, owner):
    body = ask(client, owner, UNMAPPED)

    assert body["decision"] == "UNSUPPORTED"


def test_identical_question_reuses_the_cached_proposal(client, owner, monkeypatch):
    provider = _install(
        monkeypatch, FakeProvider({"intent_type": "business_query", "metric": "net_revenue"})
    )

    first = ask(client, owner, UNMAPPED)
    second = ask(client, owner, UNMAPPED)

    assert first["decision"] == second["decision"] == "CLEAR"
    assert provider.calls == 1, "a repeated question must not spend a second model call"


def test_rules_engine_answers_without_calling_the_model(client, owner, monkeypatch):
    provider = _install(monkeypatch, FakeProvider({"intent_type": "business_query", "metric": "order_count"}))

    body = ask(client, owner, "How many orders were received last month?")

    assert body["decision"] == "CLEAR"
    assert provider.calls == 0, "clear questions must not spend a model call"
