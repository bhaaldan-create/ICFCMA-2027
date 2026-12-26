from fastapi.testclient import TestClient


def test_mcp_requires_auth(client: TestClient):
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert response.status_code in {401, 403}
    assert "Invalid Host header" not in response.text


def test_mcp_client_token_and_tools(admin_session: TestClient):
    created = admin_session.post("/api/admin/mcp/clients", json={"name": "ChatGPT"})
    assert created.status_code == 200, created.text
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
    session_id = initialize.headers.get("mcp-session-id")
    if session_id:
        headers["Mcp-Session-Id"] = session_id
        admin_session.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
    listed = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    payload = listed.json() if listed.headers.get("content-type", "").startswith("application/json") else {}
    text = listed.text
    assert "list_committees" in text or "list_committees" in str(payload)
