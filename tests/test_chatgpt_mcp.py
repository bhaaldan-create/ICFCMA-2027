from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _mcp_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }


def _initialize(client: TestClient, token: str):
    headers = _mcp_headers(token)
    response = client.post(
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
    return response, headers


def _call_tool(client: TestClient, headers: dict, name: str, arguments: dict | None = None):
    return client.post(
        "/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
    )


def test_oauth_metadata_and_health(client: TestClient):
    meta = client.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200
    body = meta.json()
    assert "S256" in body["code_challenge_methods_supported"]
    assert body["registration_endpoint"].endswith("/oauth/register")
    assert body["authorization_endpoint"].endswith("/oauth/authorize")
    resource = client.get("/.well-known/oauth-protected-resource")
    assert resource.status_code == 200
    assert resource.json()["resource"].endswith("/mcp")
    health = client.get("/api/mcp/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    assert health.json()["public_deployment"] is False
    unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert unauth.status_code in {401, 403}
    assert "www-authenticate" in {k.lower() for k in unauth.headers.keys()}


def test_oauth_pkce_and_mcp_tools(admin_session: TestClient):
    registered = admin_session.post(
        "/oauth/register",
        json={
            "client_name": "ChatGPT",
            "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert registered.status_code == 200, registered.text
    client_id = registered.json()["client_id"]
    verifier, challenge = _pkce()
    authorize = admin_session.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": "conference:read conference:write",
            "state": "xyz",
            "resource": "http://127.0.0.1:8080/mcp",
        },
    )
    assert authorize.status_code == 200
    assert "Approve access" in authorize.text
    consent = admin_session.post(
        "/oauth/authorize",
        data={
            "approve": "yes",
            "query": (
                "response_type=code&client_id="
                + client_id
                + "&redirect_uri=https://chatgpt.com/connector_platform_oauth_redirect"
                + "&code_challenge="
                + challenge
                + "&code_challenge_method=S256&scope=conference:read conference:write"
                + "&state=xyz&resource=http://127.0.0.1:8080/mcp"
            ),
        },
        follow_redirects=False,
    )
    assert consent.status_code == 302, consent.text
    location = consent.headers["location"]
    code = parse_qs(urlparse(location).query)["code"][0]
    token_response = admin_session.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
            "code_verifier": verifier,
            "resource": "http://127.0.0.1:8080/mcp",
        },
    )
    assert token_response.status_code == 200, token_response.text
    token = token_response.json()["access_token"]
    initialize, headers = _initialize(admin_session, token)
    assert initialize.status_code == 200, initialize.text
    listed = admin_session.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    for name in [
        "search",
        "fetch",
        "list_committees",
        "request_committee_upsert",
        "request_content_update",
        "request_email",
        "request_acceptance_tracking",
        "edas_integration_status",
        "list_approvals",
        "mcp_health",
    ]:
        assert name in listed.text

    health = _call_tool(admin_session, headers, "mcp_health")
    assert health.status_code == 200, health.text
    committees = _call_tool(admin_session, headers, "list_committees", {"committee_type": "scientific"})
    assert committees.status_code == 200
    assert "Jan Oliver Schwarz" in committees.text

    requested = _call_tool(
        admin_session,
        headers,
        "request_committee_upsert",
        {"name_en": "Pending Member", "committee_type": "organizing", "name_ar": "عضو معلّق"},
    )
    assert requested.status_code == 200, requested.text
    assert "pending" in requested.text
    public = admin_session.get("/api/public/committees?committee_type=organizing&lang=en")
    names = [m["name"] for m in public.json()["members"]]
    assert "Pending Member" not in names

    approvals = admin_session.get("/api/admin/approvals")
    pending = [row for row in approvals.json()["approvals"] if row["status"] == "pending"]
    assert pending
    approved = admin_session.post(f"/api/admin/approvals/{pending[0]['id']}/approve", json={"note": "ok"})
    assert approved.status_code == 200, approved.text
    public_after = admin_session.get("/api/public/committees?committee_type=organizing&lang=en")
    names_after = [m["name"] for m in public_after.json()["members"]]
    assert "Pending Member" in names_after

    email = _call_tool(
        admin_session,
        headers,
        "request_email",
        {"to_address": "author@example.com", "subject": "Status", "body": "Queued only", "send_now": True},
    )
    assert email.status_code == 200
    pending_email = [
        row for row in admin_session.get("/api/admin/approvals").json()["approvals"] if row["status"] == "pending"
    ]
    assert pending_email
    applied = admin_session.post(f"/api/admin/approvals/{pending_email[0]['id']}/approve", json={"note": "queue"})
    assert applied.status_code == 200
    assert applied.json()["result"]["status"] == "queued_unconfigured"

    audit = admin_session.get("/api/admin/audit")
    actions = [row["action"] for row in audit.json()["logs"]]
    assert "oauth_token_issued" in actions
    assert "approval_approved" in actions


def test_read_only_token_cannot_write(admin_session: TestClient):
    created = admin_session.post("/api/admin/mcp/clients", json={"name": "ChatGPT"})
    client_id = created.json()["client_id"]
    secret = created.json()["client_secret"]
    token_response = admin_session.post(
        "/oauth/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
            "scope": "conference:read",
            "resource": "http://127.0.0.1:8080/mcp",
        },
    )
    assert token_response.status_code == 200, token_response.text
    token = token_response.json()["access_token"]
    initialize, headers = _initialize(admin_session, token)
    assert initialize.status_code == 200
    denied = _call_tool(
        admin_session,
        headers,
        "request_content_update",
        {"key": "notice", "lang": "en", "title": "Notice", "body": "Should not apply"},
    )
    assert denied.status_code == 200
    assert "required write scope" in denied.text or "error" in denied.text.lower()
    content = admin_session.get("/api/public/content?lang=en")
    assert "notice" not in content.json()["blocks"]
