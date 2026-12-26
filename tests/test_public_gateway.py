from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from backend.public_gateway import create_gateway
from backend.public_paths import is_public_path, normalize_public_path


def test_public_path_allowlist():
    allowed = [
        "/mcp",
        "/mcp/",
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-protected-resource/mcp",
        "/oauth/authorize",
        "/oauth/token",
        "/oauth/register",
        "/api/mcp/health",
        "/static/oauth/oauth.css",
    ]
    blocked = [
        "/",
        "/admin",
        "/portal",
        "/ar.html",
        "/api/admin/audit",
        "/api/docs",
        "/api/auth/login",
        "/static/admin/admin.js",
        "/data/icfcma.db",
        "/mcp/../admin",
        "/oauth/../admin",
        "/%2e%2e/admin",
    ]
    for path in allowed:
        assert is_public_path(path), path
    for path in blocked:
        assert not is_public_path(path), path
    assert normalize_public_path("/mcp/../admin") == "/admin"


def test_gateway_proxies_only_allowed_paths():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"path": request.url.path})

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_gateway("http://origin.test", client=upstream)
    with TestClient(app) as gateway:
        assert gateway.get("/mcp").status_code == 200
        assert gateway.get("/api/mcp/health").status_code == 200
        assert gateway.get("/.well-known/oauth-authorization-server").status_code == 200
        assert gateway.get("/admin").status_code == 404
        assert gateway.get("/portal").status_code == 404
        assert gateway.get("/api/admin/users").status_code == 404
        assert gateway.get("/api/docs").status_code == 404
        assert gateway.get("/").status_code == 404
        assert gateway.get("/static/admin/index.html").status_code == 404
        assert gateway.get("/mcp/../admin").status_code == 404
    assert "/admin" not in seen
    assert "/mcp" in seen
    assert "/api/mcp/health" in seen
