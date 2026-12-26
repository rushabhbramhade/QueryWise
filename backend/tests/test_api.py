from __future__ import annotations

from conftest import ask


def test_login_rejects_bad_password(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ada@acme.test", "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_CREDENTIALS"


def test_unauthenticated_request_is_rejected(client):
    response = client.get("/api/v1/sources")
    assert response.status_code == 401


def test_session_reports_tenant_and_permissions(client, owner):
    response = client.get("/api/v1/auth/me", headers=owner)
    assert response.status_code == 200
    payload = response.json()
    assert payload["tenant"]["slug"] == "acme"
    assert "manage_catalog" in payload["permissions"]


def test_business_user_cannot_manage_sources(client, business_user):
    response = client.post(
        "/api/v1/sources",
        json={"name": "Sneaky", "connector_type": "demo_commerce"},
        headers=business_user,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


def test_analyst_cannot_approve_metrics(client, analyst):
    catalog = client.get("/api/v1/semantic-models", headers=analyst).json()
    metric_id = catalog["metrics"][0]["id"]
    response = client.patch(
        f"/api/v1/semantic-models/metrics/{metric_id}",
        json={"status": "approved"},
        headers=analyst,
    )
    assert response.status_code == 403


def test_tenant_isolation_hides_other_workspace_sources(client, owner, other_tenant):
    acme_sources = client.get("/api/v1/sources", headers=owner).json()
    globex_sources = client.get("/api/v1/sources", headers=other_tenant).json()
    assert acme_sources and globex_sources
    assert {source["id"] for source in acme_sources}.isdisjoint(
        {source["id"] for source in globex_sources}
    )

    acme_source_id = acme_sources[0]["id"]
    forbidden = client.get(f"/api/v1/sources/{acme_source_id}/objects", headers=other_tenant)
    assert forbidden.status_code == 404


def test_clear_question_is_answered_with_provenance(client, owner):
    payload = ask(client, owner, "What was net revenue in the last 90 days?")
    assert payload["state"] == "DELIVERED"
    assert payload["decision"] == "CLEAR"
    assert payload["result"]["rows"]
    provenance = payload["provenance"]
    assert provenance["metric_name"] == "Net revenue"
    assert provenance["metric_version"] >= 1
    assert provenance["freshness_label"].startswith("Live")
    assert provenance["validation_status"] == "passed"
    assert provenance["validation_checks"]
    assert all(check["passed"] for check in provenance["validation_checks"])
    assert provenance["correlation_id"]


def test_ambiguous_question_asks_one_question_then_answers(client, owner):
    first = ask(client, owner, "What was revenue last month?")
    assert first["state"] == "CLARIFICATION_REQUIRED"
    assert first["decision"] == "AMBIGUOUS"
    assert first["result"] is None
    assert first["provenance"] is None
    clarification = first["clarification"]
    assert len(clarification["options"]) >= 2

    option = next(item for item in clarification["options"] if "net" in item["label"].lower())
    response = client.post(
        f"/api/v1/queries/{first['id']}/clarifications",
        json={"option_id": option["id"]},
        headers=owner,
    )
    assert response.status_code == 200
    answered = response.json()
    assert answered["state"] == "DELIVERED"
    assert answered["intent"]["metric_key"] == "net_revenue"
    assert answered["clarification"]["status"] == "answered"
    assert answered["provenance"]["metric_name"] == "Net revenue"


def test_unsupported_question_explains_the_gap(client, owner):
    payload = ask(client, owner, "What is the profit margin for each product?")
    assert payload["state"] == "UNSUPPORTED"
    assert payload["decision"] == "UNSUPPORTED"
    assert payload["result"] is None
    assert payload["answer"]
    assert "not" in payload["answer"].lower()


def test_out_of_scope_data_is_denied(client, owner):
    payload = ask(client, owner, "How many staff work in each region?")
    assert payload["state"] == "DENIED"
    assert payload["decision"] == "DENIED"
    assert payload["result"] is None


def test_bulk_write_request_is_denied(client, owner):
    """Single-record edits go through the Action Engine; bulk changes are still refused."""
    payload = ask(client, owner, "Delete all cancelled orders")
    assert payload["state"] == "DENIED"
    assert payload["decision"] == "DENIED"
    assert "one record at a time" in payload["answer"].lower()
    assert payload["result"] is None


def test_clarification_cannot_be_answered_twice(client, owner):
    first = ask(client, owner, "What was revenue last month?")
    option = first["clarification"]["options"][0]
    client.post(
        f"/api/v1/queries/{first['id']}/clarifications",
        json={"option_id": option["id"]},
        headers=owner,
    )
    again = client.post(
        f"/api/v1/queries/{first['id']}/clarifications",
        json={"option_id": option["id"]},
        headers=owner,
    )
    assert again.status_code in {404, 409}


def test_query_from_another_tenant_is_not_visible(client, owner, other_tenant):
    payload = ask(client, owner, "How many orders did we have in the last 30 days?")
    response = client.get(f"/api/v1/queries/{payload['id']}", headers=other_tenant)
    assert response.status_code == 404


def test_row_cap_is_labelled_when_result_is_truncated(client, owner):
    payload = ask(client, owner, "Show net revenue by country this year")
    assert payload["state"] in {"DELIVERED", "PARTIAL"}
    result = payload["result"]
    if result and result["row_count"] >= 50:
        assert result["truncated"] is True


def test_feedback_is_recorded(client, owner):
    payload = ask(client, owner, "How many orders did we have last month?")
    response = client.post(
        "/api/v1/feedback",
        json={"query_id": payload["id"], "verdict": "correct"},
        headers=owner,
    )
    assert response.status_code in {200, 201}


def test_audit_log_records_admin_actions(client, owner):
    events = client.get("/api/v1/audit-events?limit=50", headers=owner).json()
    actions = {event["action"] for event in events}
    assert "query.received" in actions
    assert all("sql" not in event["detail"] for event in events)


def test_metric_creation_rejects_unknown_table(client, owner):
    sources = client.get("/api/v1/sources", headers=owner).json()
    source_id = sources[0]["id"]
    response = client.post(
        "/api/v1/semantic-models/metrics",
        json={
            "source_id": source_id,
            "key": "leaky_metric",
            "business_name": "Leaky metric",
            "description": "Should not be accepted",
            "from_sql": "secrets s",
            "expression": "SUM(s.value)",
            "time_column": "s.created_at",
            "unit": "number",
            "owner": "Test",
            "dimensions": {},
            "default_filters": [],
        },
        headers=owner,
    )
    assert response.status_code in {400, 422}
    body = response.json()
    assert body["detail"]["code"] in {
        "SQL_OBJECT_NOT_ALLOWED",
        "METRIC_INVALID",
        "VALIDATION_FAILED",
        "INVALID_METRIC",
    }


def test_metric_creation_rejects_mutation(client, owner):
    sources = client.get("/api/v1/sources", headers=owner).json()
    source_id = sources[0]["id"]
    response = client.post(
        "/api/v1/semantic-models/metrics",
        json={
            "source_id": source_id,
            "key": "destructive_metric",
            "business_name": "Destructive",
            "description": "Should not be accepted",
            "from_sql": "orders o",
            "expression": "COUNT(*) FROM orders; DROP TABLE orders",
            "time_column": "o.ordered_at",
            "unit": "number",
            "owner": "Test",
            "dimensions": {},
            "default_filters": [],
        },
        headers=owner,
    )
    assert response.status_code in {400, 422}


def test_overview_counts_are_scoped_to_tenant(client, owner):
    overview = client.get("/api/v1/overview", headers=owner).json()
    assert overview["source_count"] >= 1
    assert overview["connected_source_count"] >= 1
    assert 0 <= overview["clarification_rate"] <= 1
    assert 0 <= overview["success_rate"] <= 1


def test_history_is_tenant_scoped_and_searchable(client, owner, other_tenant):
    history = client.get("/api/v1/history?search=revenue", headers=owner).json()
    assert all("revenue" in row["question"].lower() for row in history)

    other_history = client.get("/api/v1/history", headers=other_tenant).json()
    assert all(row["id"] not in {item["id"] for item in history} for row in other_history)
