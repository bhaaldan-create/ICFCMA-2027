from fastapi.testclient import TestClient


def test_control_center_lists_five_workflows(admin_session: TestClient):
    response = admin_session.get("/api/admin/automation")
    assert response.status_code == 200, response.text
    body = response.json()
    keys = [row["key"] for row in body["workflows"]]
    assert keys == [
        "email_committees",
        "manuscripts_review",
        "publishers",
        "website_edas",
        "monitoring_backups",
    ]
    assert body["draft_only"] is True
    assert body["external_actions_authorized"] is False
    assert body["scheduler"] == "disabled"


def test_workflow_enable_schedule_and_run_now(admin_session: TestClient):
    disabled = admin_session.patch("/api/admin/automation/workflows/email_committees", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text
    blocked = admin_session.post("/api/admin/automation/workflows/email_committees/run", json={})
    assert blocked.status_code == 400
    enabled = admin_session.patch(
        "/api/admin/automation/workflows/email_committees",
        json={"enabled": True, "mode": "approval", "interval_minutes": 30},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["interval_minutes"] == 30
    run = admin_session.post("/api/admin/automation/workflows/email_committees/run", json={})
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "ok"
    assert run.json()["result"]["external_action"] == "not_taken"
    history = admin_session.get("/api/admin/automation").json()["history"]
    assert history
    assert history[0]["workflow_key"] == "email_committees"


def test_automatic_mode_blocked_until_authorized(admin_session: TestClient):
    denied = admin_session.patch("/api/admin/automation/workflows/publishers", json={"mode": "automatic"})
    assert denied.status_code == 400
    authorized = admin_session.post(
        "/api/admin/automation/external-actions",
        json={"authorized": True, "confirm": True},
    )
    assert authorized.status_code == 200
    allowed = admin_session.patch("/api/admin/automation/workflows/publishers", json={"mode": "automatic"})
    assert allowed.status_code == 200, allowed.text
    reset = admin_session.post(
        "/api/admin/automation/external-actions",
        json={"authorized": False, "confirm": True},
    )
    assert reset.status_code == 200


def test_mcp_can_list_and_run_automation(admin_session: TestClient):
    created = admin_session.post("/api/admin/mcp/clients", json={"name": "ChatGPT"})
    token = created.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    initialize = admin_session.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        },
    )
    assert initialize.status_code == 200, initialize.text
    listed = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    assert "list_automation_workflows" in listed.text
    assert "request_automation_run" in listed.text
    ran = admin_session.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "request_automation_run", "arguments": {"key": "publishers"}},
        },
    )
    assert ran.status_code == 200, ran.text
    assert "not_taken" in ran.text or "publishers" in ran.text
