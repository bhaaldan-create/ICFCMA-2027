from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import reset_settings_cache
from backend.db import reset_engine
from backend.security import reset_login_rate


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("ICFCMA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ICFCMA_SECRET_KEY", "test-secret-key-not-for-production")
    monkeypatch.setenv("ICFCMA_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("ICFCMA_BOOTSTRAP_ADMIN_PASSWORD", "AdminPass123!")
    monkeypatch.setenv("ICFCMA_PUBLIC_BASE_URL", "http://127.0.0.1:8080")
    monkeypatch.setenv("ICFCMA_MCP_RESOURCE_URL", "http://127.0.0.1:8080/mcp")
    monkeypatch.delenv("GMAIL_SMTP_USER", raising=False)
    monkeypatch.delenv("GMAIL_SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("GMAIL_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GMAIL_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("SCOPUS_API_KEY", raising=False)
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


@pytest.fixture()
def admin_session(client: TestClient):
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "AdminPass123!"},
    )
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf"]
    client.headers.update({"X-CSRF-Token": csrf})
    return client
