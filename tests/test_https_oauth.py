from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import reset_settings_cache
from backend.db import reset_engine
from backend.security import reset_login_rate


@pytest.fixture()
def https_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("ICFCMA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ICFCMA_SECRET_KEY", "test-secret-key-not-for-production")
    monkeypatch.setenv("ICFCMA_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ICFCMA_BOOTSTRAP_ADMIN_PASSWORD", "AdminPass123!")
    monkeypatch.setenv("ICFCMA_PUBLIC_BASE_URL", "https://mcp.example.test")
    monkeypatch.setenv("ICFCMA_MCP_RESOURCE_URL", "https://mcp.example.test/mcp")
    monkeypatch.setenv("ICFCMA_ALLOWED_HOSTS", "mcp.example.test")
    monkeypatch.setenv("ICFCMA_PUBLIC_DEPLOYMENT", "true")
    monkeypatch.setenv("ICFCMA_DISABLE_SCHEDULER", "1")
    reset_settings_cache()
    reset_engine()
    reset_login_rate()
    from backend.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client
    reset_engine()
    reset_settings_cache()
    reset_login_rate()


def test_https_oauth_issuer_and_resource(https_client: TestClient):
    meta = https_client.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200
    body = meta.json()
    assert body["issuer"] == "https://mcp.example.test"
    assert body["authorization_endpoint"] == "https://mcp.example.test/oauth/authorize"
    assert body["token_endpoint"] == "https://mcp.example.test/oauth/token"
    assert body["registration_endpoint"] == "https://mcp.example.test/oauth/register"
    assert "S256" in body["code_challenge_methods_supported"]
    resource = https_client.get("/.well-known/oauth-protected-resource")
    assert resource.status_code == 200
    payload = resource.json()
    assert payload["resource"] == "https://mcp.example.test/mcp"
    assert payload["authorization_servers"] == ["https://mcp.example.test"]
    assert "resource_documentation" not in payload
    health = https_client.get("/api/mcp/health")
    assert health.json()["public_deployment"] is True
    assert health.json()["public_mcp_endpoint"] == "https://mcp.example.test/mcp"


def test_https_host_header_allows_mcp_challenge(https_client: TestClient):
    response = https_client.post(
        "/mcp",
        headers={"Host": "mcp.example.test"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert response.status_code in {401, 403}
    assert "Invalid Host header" not in response.text


def test_authorize_rejects_unregistered_chatgpt_redirect(https_client: TestClient):
    registered = https_client.post(
        "/oauth/register",
        json={
            "client_name": "ChatGPT",
            "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert registered.status_code == 200, registered.text
    response = https_client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": registered.json()["client_id"],
            "redirect_uri": "https://chatgpt.com/not-registered-callback",
            "code_challenge": "abc",
            "code_challenge_method": "S256",
        },
    )
    assert response.status_code == 400


def test_register_rejects_untrusted_redirect(https_client: TestClient):
    response = https_client.post(
        "/oauth/register",
        json={
            "client_name": "Bad",
            "redirect_uris": ["https://evil.example/callback"],
            "token_endpoint_auth_method": "none",
        },
    )
    assert response.status_code == 400


def test_oauth_pages_use_public_css(https_client: TestClient):
    css = https_client.get("/static/oauth/oauth.css")
    assert css.status_code == 200
    assert "login-wrap" in css.text
