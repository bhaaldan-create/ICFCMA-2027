from fastapi.testclient import TestClient


def test_revoke_mcp_client_blocks_old_token(admin_session: TestClient):
    created = admin_session.post("/api/admin/mcp/clients", json={"name": "ChatGPT"})
    assert created.status_code == 200, created.text
    token = created.json()["access_token"]
    client_id = created.json()["client_id"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    listed = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    revoked = admin_session.post(f"/api/admin/mcp/clients/{client_id}/revoke", json={})
    assert revoked.status_code == 200, revoked.text
    blocked = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
    )
    assert blocked.status_code in {401, 403}
