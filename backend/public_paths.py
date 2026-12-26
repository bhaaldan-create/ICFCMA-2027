from __future__ import annotations

from posixpath import normpath
from urllib.parse import unquote

PUBLIC_EXACT_PATHS = frozenset(
    {
        "/mcp",
        "/.well-known/oauth-authorization-server",
        "/.well-known/openid-configuration",
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/oauth/register",
        "/oauth/authorize",
        "/oauth/token",
        "/api/mcp/health",
        "/static/oauth/oauth.css",
    }
)


def normalize_public_path(path: str) -> str | None:
    if not path:
        return None
    decoded = unquote(path.split("?", 1)[0])
    if "\\" in decoded or "\x00" in decoded:
        return None
    if not decoded.startswith("/"):
        decoded = "/" + decoded
    normalized = normpath(decoded)
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    if normalized != "/" and normalized.endswith("/"):
        normalized = normalized.rstrip("/")
    return normalized or "/"


def is_public_path(path: str) -> bool:
    normalized = normalize_public_path(path)
    if not normalized:
        return False
    if normalized in PUBLIC_EXACT_PATHS:
        return True
    return normalized.startswith("/mcp/")
