"""Action Engine tests: preview, confirmation, permissions, concurrency, verification, undo.

These tests exercise the real connector against the per-tenant demo sandbox, so a passing test
means a row really was written, read back and (where applicable) restored.
"""

from __future__ import annotations


def preview(client, headers, **payload):
    response = client.post("/api/v1/actions/previews", json=payload, headers=headers)
    return response


def confirm(client, headers, action_id, token, confirm_text=None):
    body = {"token": token}
    if confirm_text is not None:
        body["confirm_text"] = confirm_text
    return client.post(f"/api/v1/actions/{action_id}/confirm", json=body, headers=headers)


def token_for(client, headers, action_id):
    response = client.get(f"/api/v1/actions/{action_id}/token", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["token"]


def source_id(client, headers):
    sources = client.get("/api/v1/sources", headers=headers).json()
    return next(source["id"] for source in sources if source["status"] == "connected")


def create_customer(client, headers, name="Test Person", segment="consumer"):
    response = preview(
        client,
        headers,
        object="customers",
        operation="create",
        values={"name": name, "country": "Ireland", "segment": segment},
    )
    assert response.status_code == 201, response.text
    action = response.json()
    done = confirm(client, headers, action["id"], action["confirmation_token"])
    assert done.status_code == 200, done.text
    return done.json()


def test_create_preview_does_not_write(client, owner):
    before = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Count all customers"},
        headers=owner,
    ).json()
    response = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"name": "Preview Only", "country": "Spain", "segment": "consumer"},
    )

    assert response.status_code == 201, response.text
    action = response.json()
    assert action["status"] == "PREVIEW"
    assert action["confirmation_token"]
    assert action["changes"]
    assert action["affected_rows"] == 0

    after = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Count all customers"},
        headers=owner,
    ).json()
    assert before["result"]["rows"] == after["result"]["rows"]


def test_create_confirm_writes_and_verifies(client, owner):
    action = create_customer(client, owner, name="Maeve Byrne")

    assert action["status"] == "EXECUTED"
    assert action["verified"] is True
    assert action["affected_rows"] == 1
    assert action["executed_at"]

    check = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Show customers named Maeve Byrne"},
        headers=owner,
    ).json()
    assert check["result"]["row_count"] == 1


def test_confirmation_token_is_required_and_single_use(client, owner):
    action = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"name": "Token Check", "country": "France", "segment": "consumer"},
    ).json()

    wrong = confirm(client, owner, action["id"], "not-the-right-token-at-all")
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "TOKEN_INVALID"

    ok = confirm(client, owner, action["id"], action["confirmation_token"])
    assert ok.status_code == 200

    again = confirm(client, owner, action["id"], action["confirmation_token"])
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "ACTION_NOT_PENDING"


def test_preview_expires(client, owner, db_session):
    from datetime import UTC, datetime, timedelta

    from app.models import ActionRequest

    action = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"name": "Expired", "country": "Spain", "segment": "consumer"},
    ).json()
    row = db_session.get(ActionRequest, action["id"])
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    response = confirm(client, owner, action["id"], action["confirmation_token"])
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ACTION_EXPIRED"


def test_update_requires_existing_record_and_shows_diff(client, owner):
    created = create_customer(client, owner, name="Diff Person")
    key = created["key"]

    missing = preview(client, owner, object="customers", operation="update", key={"id": 999999}, values={"name": "X"})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "RECORD_NOT_FOUND"

    update = preview(
        client,
        owner,
        object="customers",
        operation="update",
        key={"id": int(key["id"])},
        values={"country": "Germany"},
    )
    assert update.status_code == 201, update.text
    action = update.json()
    changes = {change["field"]: change for change in action["changes"]}
    assert "country" in changes
    assert changes["country"]["after"] == "Germany"

    done = confirm(client, owner, action["id"], action["confirmation_token"])
    assert done.status_code == 200
    assert done.json()["verified"] is True


def test_update_rejects_unknown_and_key_fields(client, owner):
    created = create_customer(client, owner, name="Field Check")

    unknown = preview(
        client,
        owner,
        object="customers",
        operation="update",
        key={"id": int(created["key"]["id"])},
        values={"not_a_column": "x"},
    )
    assert unknown.status_code == 400
    assert unknown.json()["detail"]["code"] == "FIELD_NOT_WRITABLE"

    key_change = preview(
        client,
        owner,
        object="customers",
        operation="update",
        key={"id": int(created["key"]["id"])},
        values={"id": 12345},
    )
    assert key_change.status_code == 400
    assert key_change.json()["detail"]["code"] == "KEY_IMMUTABLE"


def test_update_detects_concurrent_change(client, owner, db_session):


    created = create_customer(client, owner, name="Race Person")
    action = preview(
        client,
        owner,
        object="customers",
        operation="update",
        key={"id": int(created["key"]["id"])},
        values={"country": "Spain"},
    ).json()

    # Someone else edits the row between preview and confirmation.
    import asyncio

    from app.connectors.base import WriteRequest
    from app.connectors.registry import build_connector
    from app.db import SessionLocal
    from app.models import DataSource

    session = SessionLocal()
    source = session.get(DataSource, action["source_id"])
    asyncio.run(
        build_connector(source).execute_write(
            WriteRequest(
                sql='UPDATE "customers" SET "country" = :c WHERE "id" = :i',
                params={"c": "France", "i": int(created["key"]["id"])},
                timeout_ms=2000,
            )
        )
    )
    session.close()

    response = confirm(client, owner, action["id"], action["confirmation_token"])
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "CONCURRENT_MODIFICATION"


def test_delete_requires_the_typed_phrase(client, owner):
    created = create_customer(client, owner, name="Delete Me")
    action = preview(
        client,
        owner,
        object="customers",
        operation="delete",
        key={"id": int(created["key"]["id"])},
    ).json()

    assert action["requires_confirmation_text"] == "DELETE"

    refused = confirm(client, owner, action["id"], action["confirmation_token"])
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "CONFIRMATION_REQUIRED"

    done = confirm(client, owner, action["id"], action["confirmation_token"], confirm_text="DELETE")
    assert done.status_code == 200, done.text
    assert done.json()["verified"] is True

    check = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Show customers named Delete Me"},
        headers=owner,
    ).json()
    assert check["result"]["row_count"] == 0


def test_delete_can_be_undone_once(client, owner):
    created = create_customer(client, owner, name="Undo Me")
    action = preview(
        client,
        owner,
        object="customers",
        operation="delete",
        key={"id": int(created["key"]["id"])},
    ).json()
    confirm(client, owner, action["id"], action["confirmation_token"], confirm_text="DELETE")

    restored = client.post(f"/api/v1/actions/{action['id']}/undo", headers=owner)
    assert restored.status_code == 200, restored.text
    assert restored.json()["undone_at"]

    check = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Show customers named Undo Me"},
        headers=owner,
    ).json()
    assert check["result"]["row_count"] == 1

    twice = client.post(f"/api/v1/actions/{action['id']}/undo", headers=owner)
    assert twice.status_code == 409


def test_business_user_cannot_preview_writes(client, business_user):
    response = preview(
        client,
        business_user,
        object="customers",
        operation="create",
        values={"name": "Nope", "country": "Spain", "segment": "consumer"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


def test_analyst_can_create_but_not_delete(client, analyst):
    created = preview(
        client,
        analyst,
        object="customers",
        operation="create",
        values={"name": "Analyst Made", "country": "Ireland", "segment": "consumer"},
    )
    assert created.status_code == 201, created.text
    action = created.json()
    done = confirm(client, analyst, action["id"], action["confirmation_token"]).json()

    delete = preview(client, analyst, object="customers", operation="delete", key={"id": int(done["key"]["id"])})
    assert delete.status_code == 403
    assert delete.json()["detail"]["code"] == "FORBIDDEN"


def test_read_only_source_refuses_writes(client, owner, db_session):
    from app.models import DataSource

    source = db_session.get(DataSource, source_id(client, owner))
    capabilities = dict(source.capabilities or {})
    capabilities["write_capabilities"] = []
    source.capabilities = capabilities
    db_session.commit()

    try:
        response = preview(
            client,
            owner,
            object="customers",
            operation="create",
            values={"name": "Blocked", "country": "Spain", "segment": "consumer"},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "SOURCE_READ_ONLY"
    finally:
        # Assign a fresh dict: in-place mutation of the same object is not a change SQLAlchemy sees.
        source.capabilities = {**capabilities, "write_capabilities": ["create", "update", "delete"]}
        db_session.commit()


def test_views_are_not_writable(client, owner):
    response = preview(
        client,
        owner,
        object="order_revenue",
        operation="create",
        values={"order_id": 1},
    )
    assert response.status_code in {409, 400}
    assert response.json()["detail"]["code"] in {"OBJECT_READ_ONLY", "FIELD_NOT_WRITABLE"}


def test_duplicate_primary_key_is_refused_at_preview(client, owner):
    created = create_customer(client, owner, name="Dup One")
    response = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"id": int(created["key"]["id"]), "name": "Dup Two", "country": "Spain", "segment": "consumer"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "DUPLICATE_RECORD"


def test_foreign_key_is_checked(client, owner):
    response = preview(
        client,
        owner,
        object="orders",
        operation="create",
        values={"customer_id": 999999, "status": "pending", "channel": "web", "currency": "GBP"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "FOREIGN_KEY_MISSING"


def test_required_fields_are_reported(client, owner):
    response = preview(
        client, owner, object="customers", operation="create", values={"name": "No Country"}
    )
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "REQUIRED_FIELDS_MISSING"
    assert "country" in detail["message"].lower() and "segment" in detail["message"].lower()


def test_type_validation(client, owner):
    response = preview(
        client,
        owner,
        object="orders",
        operation="create",
        values={"customer_id": "not-a-number", "status": "pending"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "VALUE_TYPE_MISMATCH"


def test_other_tenant_cannot_see_or_confirm_actions(client, owner, other_tenant):
    action = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"name": "Private Row", "country": "Spain", "segment": "consumer"},
    ).json()

    listed = client.get("/api/v1/actions", headers=other_tenant).json()
    assert all(item["id"] != action["id"] for item in listed)

    fetched = client.get(f"/api/v1/actions/{action['id']}", headers=other_tenant)
    assert fetched.status_code == 404

    confirmed = confirm(client, other_tenant, action["id"], action["confirmation_token"])
    assert confirmed.status_code == 404


def test_write_is_isolated_between_tenants(client, owner, other_tenant):
    name = "Tenant Isolation Check"
    create_customer(client, owner, name=name)

    own = client.post(
        "/api/v1/queries?wait=true", json={"question": f"Show customers named {name}"}, headers=owner
    ).json()
    other = client.post(
        "/api/v1/queries?wait=true", json={"question": f"Show customers named {name}"}, headers=other_tenant
    ).json()

    assert own["result"]["row_count"] == 1
    assert other["result"]["row_count"] == 0


def test_cancel_stops_a_pending_action(client, owner):
    action = preview(
        client,
        owner,
        object="customers",
        operation="create",
        values={"name": "Cancelled", "country": "Spain", "segment": "consumer"},
    ).json()

    cancelled = client.post(f"/api/v1/actions/{action['id']}/cancel", headers=owner)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    response = confirm(client, owner, action["id"], action["confirmation_token"])
    assert response.status_code == 409


def test_action_history_records_the_audit_trail(client, owner):
    created = create_customer(client, owner, name="Audit Person")

    events = client.get("/api/v1/audit-events?limit=100", headers=owner).json()
    actions = [event for event in events if event["action"].startswith("action.")]
    assert any(event["resource_id"] == created["id"] for event in actions)
    executed = next(
        event
        for event in actions
        if event["resource_id"] == created["id"] and event["action"] == "action.executed"
    )
    assert executed["detail"]["operation"] == "create"
    assert executed["detail"]["verified"] is True
    # Audit detail carries hashes and field names, never the row values themselves.
    assert "after" not in executed["detail"]


def test_natural_language_change_request_creates_a_preview(client, owner):
    body = client.post(
        "/api/v1/queries?wait=true",
        json={
            "question": "Create a customer named NL Person with country Spain and segment consumer"
        },
        headers=owner,
    ).json()

    assert body["answer_kind"] == "action_preview"
    assert body["state"] == "ACTION_REQUIRED"
    assert body["action"]["status"] == "PREVIEW"
    assert body["result"] is None
    assert "confirm" in body["answer"].lower()


def test_incomplete_change_request_asks_for_the_missing_field(client, owner):
    body = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Create a customer named NL Person"},
        headers=owner,
    ).json()

    assert body["state"] == "CLARIFICATION_REQUIRED"
    assert "segment" in body["clarification"]["prompt"].lower()
    assert body["result"] is None


def test_natural_language_delete_needs_an_identifier(client, owner):
    body = client.post(
        "/api/v1/queries?wait=true",
        json={"question": "Delete the customer record"},
        headers=owner,
    ).json()

    assert body["state"] in {"CLARIFICATION_REQUIRED", "DENIED"}
    assert body["result"] is None


def test_delete_reports_undo_until_it_is_used(client, owner):
    """The response must say a delete can be undone, then stop offering it once restored."""
    created = create_customer(client, owner, name="Undo Flag")
    action = preview(
        client,
        owner,
        object="customers",
        operation="delete",
        key={"id": int(created["key"]["id"])},
    ).json()
    assert action["undo_available"] is False

    done = confirm(client, owner, action["id"], action["confirmation_token"], confirm_text="DELETE").json()
    assert done["status"] == "EXECUTED"
    assert done["undo_available"] is True

    restored = client.post(f"/api/v1/actions/{action['id']}/undo", headers=owner).json()
    assert restored["undone_at"]
    assert restored["undo_available"] is False


def test_create_never_offers_undo(client, owner):
    created = create_customer(client, owner, name="No Undo")
    assert created["status"] == "EXECUTED"
    assert created["undo_available"] is False


def test_confirm_rejects_unknown_fields(client, owner):
    """A misspelled confirmation field must fail loudly instead of deleting nothing or everything."""
    created = create_customer(client, owner, name="Typo Guard")
    action = preview(
        client,
        owner,
        object="customers",
        operation="delete",
        key={"id": int(created["key"]["id"])},
    ).json()
    token = token_for(client, owner, action["id"])
    response = client.post(
        f"/api/v1/actions/{action['id']}/confirm",
        json={"token": token, "confirmation_text": "DELETE"},
        headers=owner,
    )
    assert response.status_code == 422
    still_there = client.get(f"/api/v1/actions/{action['id']}", headers=owner).json()
    assert still_there["status"] == "PREVIEW"


def test_history_shows_the_action_outcome(client, owner):
    """History must show what happened to the change, not a permanent "action required"."""
    response = client.post(
        "/api/v1/queries?wait=true",
        json={
            "question": "Create a customer named History Check with country Ireland and segment consumer"
        },
        headers=owner,
    )
    query = response.json()
    action = query["action"]
    assert query["state"] == "ACTION_REQUIRED"

    def history_status():
        rows = client.get("/api/v1/history?limit=5", headers=owner).json()
        return next(row for row in rows if row["id"] == query["id"])["action_status"]

    assert history_status() == "PREVIEW"
    done = confirm(client, owner, action["id"], token_for(client, owner, action["id"]))
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "EXECUTED"
    assert history_status() == "EXECUTED"


def test_history_marks_a_restored_delete(client, owner):
    """A delete that was undone must not read as applied in history."""
    created = create_customer(client, owner, name="History Undo")
    key = int(created["key"]["id"])
    query = client.post(
        "/api/v1/queries?wait=true",
        json={"question": f"Delete customer {key}"},
        headers=owner,
    ).json()
    action = query["action"]
    confirm(client, owner, action["id"], token_for(client, owner, action["id"]), confirm_text="DELETE")
    client.post(f"/api/v1/actions/{action['id']}/undo", headers=owner)

    row = next(
        item for item in client.get("/api/v1/history?limit=5", headers=owner).json() if item["id"] == query["id"]
    )
    assert row["action_status"] == "EXECUTED"
    assert row["action_undone"] is True
