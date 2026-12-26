from __future__ import annotations

import html

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import get_db
from backend.models import User
from backend.security import check_login_rate, get_optional_user, hash_token, verify_password
from backend.services.oauth import (
    consume_authorization_code,
    create_authorization_code,
    issue_access_token,
    redirect_allowed,
    register_client,
    resolve_client,
)

router = APIRouter(tags=["oauth"])


def _issuer() -> str:
    return get_settings().icfcma_public_base_url.rstrip("/")


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
def oauth_metadata():
    base = _issuer()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "client_credentials"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
        "scopes_supported": [
            "conference:read",
            "conference:write",
            "committees:write",
            "cms:write",
            "email:write",
            "approvals:read",
        ],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource_metadata():
    settings = get_settings()
    return {
        "resource": settings.icfcma_mcp_resource_url,
        "authorization_servers": [_issuer()],
        "scopes_supported": [
            "conference:read",
            "conference:write",
            "committees:write",
            "cms:write",
            "email:write",
            "approvals:read",
        ],
        "bearer_methods_supported": ["header"],
    }


@router.post("/oauth/register")
def oauth_register(payload: dict, db: Session = Depends(get_db)):
    try:
        return register_client(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/oauth/authorize", response_class=HTMLResponse)
def authorize_form(
    request: Request,
    response_type: str = Query(...),
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query("S256"),
    scope: str = Query("conference:read conference:write"),
    state: str = Query(""),
    resource: str = Query(""),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    if response_type != "code" or code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="Only authorization code with S256 PKCE is supported")
    client = resolve_client(db, client_id)
    if not client or not redirect_allowed(client, redirect_uri):
        raise HTTPException(status_code=400, detail="Unknown client or redirect_uri")
    if not user:
        return HTMLResponse(_login_page(request.url.query))
    return HTMLResponse(
        _consent_page(
            client_name=client.name,
            query=request.url.query,
            email=user.email,
            scope=scope,
        )
    )


@router.post("/oauth/authorize")
def authorize_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    approve: str = Form("yes"),
    query: str = Form(""),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
):
    from urllib.parse import parse_qs, urlencode

    params = {k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()}
    if not user:
        client_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
        check_login_rate(client_ip)
        found = db.query(User).filter_by(email=email.lower()).first()
        if not found or not verify_password(password, found.password_hash) or found.role != "admin":
            raise HTTPException(status_code=401, detail="Administrator login required")
        user = found
    client = resolve_client(db, params.get("client_id", ""))
    redirect_uri = params.get("redirect_uri", "")
    if not client or not redirect_allowed(client, redirect_uri):
        raise HTTPException(status_code=400, detail="Unknown client or redirect_uri")
    if approve != "yes":
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(f"{redirect_uri}{sep}error=access_denied&state={params.get('state','')}", status_code=302)
    code = create_authorization_code(
        db,
        client_id=client.client_id,
        redirect_uri=redirect_uri,
        code_challenge=params.get("code_challenge", ""),
        scopes=params.get("scope", "conference:read"),
        resource=params.get("resource") or get_settings().icfcma_mcp_resource_url,
        user=user,
    )
    redirect = {
        "code": code,
        "state": params.get("state", ""),
        "iss": _issuer(),
    }
    sep = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(f"{redirect_uri}{sep}{urlencode(redirect)}", status_code=302)


@router.post("/oauth/token")
def issue_token(
    grant_type: str = Form(...),
    client_id: str = Form(...),
    client_secret: str = Form(""),
    code: str = Form(""),
    redirect_uri: str = Form(""),
    code_verifier: str = Form(""),
    resource: str = Form(""),
    scope: str = Form(""),
    db: Session = Depends(get_db),
):
    client = resolve_client(db, client_id)
    if not client:
        raise HTTPException(status_code=401, detail="invalid_client")
    if client.token_endpoint_auth_method != "none":
        if not client_secret or client.client_secret_hash != hash_token(client_secret):
            raise HTTPException(status_code=401, detail="invalid_client")
    resource = resource or get_settings().icfcma_mcp_resource_url
    if grant_type == "client_credentials":
        return issue_access_token(db, client.client_id, scope or client.scopes, resource)
    if grant_type != "authorization_code":
        raise HTTPException(status_code=400, detail="unsupported_grant_type")
    row = consume_authorization_code(
        db,
        code=code,
        client_id=client.client_id,
        redirect_uri=redirect_uri,
        code_verifier=code_verifier,
        resource=resource,
    )
    if not row:
        raise HTTPException(status_code=400, detail="invalid_grant")
    return issue_access_token(db, client.client_id, row.scopes, row.resource or resource)


def _login_page(query: str) -> str:
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>ICFCMA MCP authorization</title>
    <link rel="stylesheet" href="/static/oauth/oauth.css?v=1"></head>
    <body><div class="login-wrap"><form class="panel" method="post" action="/oauth/authorize">
    <h1>Authorize ChatGPT</h1>
    <p>Administrator login is required before ChatGPT can access conference tools.</p>
    <input type="hidden" name="query" value="{html.escape(query, quote=True)}">
    <label>Email <input name="email" type="email" required></label>
    <label>Password <input name="password" type="password" required></label>
    <button name="approve" value="yes">Sign in and continue</button>
    </form></div></body></html>"""


def _consent_page(client_name: str, query: str, email: str, scope: str) -> str:
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>ICFCMA MCP consent</title>
    <link rel="stylesheet" href="/static/oauth/oauth.css?v=1"></head>
    <body><div class="login-wrap"><form class="panel" method="post" action="/oauth/authorize">
    <h1>Allow {html.escape(client_name)}?</h1>
    <p>Signed in as {html.escape(email)}. Requested scopes: {html.escape(scope)}</p>
    <p>Write actions from ChatGPT still require administrative approval before they change conference records.</p>
    <input type="hidden" name="query" value="{html.escape(query, quote=True)}">
    <button name="approve" value="yes">Approve access</button>
    <button name="approve" value="no">Deny</button>
    </form></div></body></html>"""
