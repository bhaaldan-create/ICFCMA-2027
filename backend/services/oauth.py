from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.models import McpAccessToken, McpClient, OAuthAuthorizationCode, User
from backend.security import hash_token, new_secret

ALLOWED_SCOPES = {
    "conference:read",
    "conference:write",
    "committees:write",
    "cms:write",
    "email:write",
    "approvals:read",
}
CHATGPT_HOSTS = {"chatgpt.com", "chat.openai.com"}
TOKEN_TTL = timedelta(hours=12)
CODE_TTL = timedelta(minutes=10)


def normalize_scopes(raw: str | None) -> str:
    requested = [part for part in (raw or "conference:read conference:write").replace(",", " ").split() if part]
    granted = [scope for scope in requested if scope in ALLOWED_SCOPES]
    if "conference:read" not in granted:
        granted.insert(0, "conference:read")
    return " ".join(dict.fromkeys(granted))


def pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def issue_access_token(db: Session, client_id: str, scopes: str, resource: str) -> dict:
    token = new_secret()
    row = McpAccessToken(
        token_hash=hash_token(token),
        client_id=client_id,
        scopes=normalize_scopes(scopes),
        resource=resource or get_settings().icfcma_mcp_resource_url,
        expires_at=datetime.now(timezone.utc) + TOKEN_TTL,
    )
    db.add(row)
    client = db.query(McpClient).filter_by(client_id=client_id).first()
    if client:
        client.token_hash = row.token_hash
    db.commit()
    audit(db, client_id, "oauth_token_issued", row.scopes)
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": int(TOKEN_TTL.total_seconds()),
        "scope": row.scopes,
    }


def lookup_token(db: Session, token: str) -> McpAccessToken | None:
    row = db.query(McpAccessToken).filter_by(token_hash=hash_token(token)).first()
    if row:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < datetime.now(timezone.utc):
            return None
        client = db.query(McpClient).filter_by(client_id=row.client_id, is_active=True).first()
        if not client:
            return None
        return row
    client = db.query(McpClient).filter_by(token_hash=hash_token(token), is_active=True).first()
    if not client:
        return None
    return McpAccessToken(
        token_hash=client.token_hash,
        client_id=client.client_id,
        scopes=client.scopes,
        resource=get_settings().icfcma_mcp_resource_url,
        expires_at=datetime.now(timezone.utc) + TOKEN_TTL,
    )


def redirect_uri_permitted(redirect_uri: str) -> bool:
    parsed = urlparse(redirect_uri)
    if parsed.scheme == "https" and parsed.hostname in CHATGPT_HOSTS:
        return True
    return parsed.scheme in {"http", "https"} and parsed.hostname in {"localhost", "127.0.0.1"}


def register_client(db: Session, payload: dict) -> dict:
    redirect_uris = payload.get("redirect_uris") or []
    if not redirect_uris:
        raise ValueError("redirect_uris is required")
    if any(not redirect_uri_permitted(uri) for uri in redirect_uris):
        raise ValueError("redirect_uris must use ChatGPT HTTPS hosts or localhost")
    client_id = "icfcma_" + new_secret()[:20]
    method = payload.get("token_endpoint_auth_method") or "none"
    secret = ""
    secret_hash = ""
    if method != "none":
        secret = new_secret()
        secret_hash = hash_token(secret)
        method = "client_secret_post"
    row = McpClient(
        name=payload.get("client_name") or "ChatGPT",
        client_id=client_id,
        client_secret_hash=secret_hash,
        scopes=normalize_scopes(" ".join(payload.get("scope", "").split()) if payload.get("scope") else None),
        redirect_uris=json.dumps(redirect_uris),
        token_endpoint_auth_method=method,
    )
    db.add(row)
    db.commit()
    audit(db, client_id, "oauth_client_registered", row.name)
    result = {
        "client_id": client_id,
        "client_id_issued_at": int(datetime.now(timezone.utc).timestamp()),
        "redirect_uris": redirect_uris,
        "grant_types": ["authorization_code", "client_credentials"],
        "response_types": ["code"],
        "token_endpoint_auth_method": method,
        "scope": row.scopes,
    }
    if secret:
        result["client_secret"] = secret
    return result


def resolve_client(db: Session, client_id: str) -> McpClient | None:
    row = db.query(McpClient).filter_by(client_id=client_id, is_active=True).first()
    if row:
        return row
    if client_id.startswith("https://"):
        return _resolve_cimd(db, client_id)
    return None


def _resolve_cimd(db: Session, client_id: str) -> McpClient | None:
    parsed = urlparse(client_id)
    if parsed.scheme != "https" or parsed.hostname not in CHATGPT_HOSTS:
        return None
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            response = client.get(client_id, headers={"Accept": "application/json"})
        if response.status_code >= 400:
            return None
        payload = response.json()
    except Exception:
        return None
    redirect_uris = payload.get("redirect_uris") or []
    row = McpClient(
        name=payload.get("client_name") or "ChatGPT",
        client_id=client_id,
        client_secret_hash="",
        scopes="conference:read conference:write",
        redirect_uris=json.dumps(redirect_uris),
        token_endpoint_auth_method="none",
    )
    db.add(row)
    db.commit()
    audit(db, client_id, "oauth_cimd_client", row.name)
    return row


def redirect_allowed(client: McpClient, redirect_uri: str) -> bool:
    if not redirect_uri_permitted(redirect_uri):
        return False
    try:
        allowed = json.loads(client.redirect_uris or "[]")
    except json.JSONDecodeError:
        allowed = []
    return redirect_uri in allowed


def create_authorization_code(
    db: Session,
    *,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    scopes: str,
    resource: str,
    user: User,
) -> str:
    code = new_secret()
    db.add(
        OAuthAuthorizationCode(
            code_hash=hash_token(code),
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            scopes=normalize_scopes(scopes),
            resource=resource,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + CODE_TTL,
        )
    )
    db.commit()
    audit(db, user.email, "oauth_code_issued", client_id)
    return code


def consume_authorization_code(
    db: Session,
    *,
    code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str,
    resource: str,
) -> OAuthAuthorizationCode | None:
    row = db.query(OAuthAuthorizationCode).filter_by(code_hash=hash_token(code), consumed=False).first()
    if not row:
        return None
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        return None
    if row.client_id != client_id or row.redirect_uri != redirect_uri:
        return None
    if row.code_challenge != pkce_s256(code_verifier):
        return None
    if resource and row.resource and resource.rstrip("/") != row.resource.rstrip("/"):
        return None
    row.consumed = True
    db.commit()
    return row
