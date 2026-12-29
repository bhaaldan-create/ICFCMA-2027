from __future__ import annotations

from urllib.parse import quote

import json

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import User
from backend.security import require_csrf, require_permission
from backend.services.gmail import _last_oauth_payload, gmail_connection_status, probe_gmail
from backend.services.gmail_oauth import (
    STATE_COOKIE,
    begin_authorization,
    clear_pending_state,
    client_configured,
    disconnect,
    dump_oauth_state,
    exchange_code,
    load_oauth_state,
    load_pending_state,
    masked_client_id,
    record_oauth_event,
    save_client,
    save_pending_state,
    setup_wizard,
    import_client_json,
)

router = APIRouter(tags=["gmail-oauth"])


class GmailClientIn(BaseModel):
    client_id: str = Field(min_length=8)
    client_secret: str = Field(min_length=8)


@router.get("/api/admin/integrations/gmail/status")
def gmail_status(user: User = Depends(require_permission("integrations"))):
    payload = gmail_connection_status()
    payload["client_id_masked"] = masked_client_id()
    payload["client_configured"] = client_configured()
    payload["redirect_uri"] = payload.get("redirect_uri") or "http://127.0.0.1:8080/oauth/gmail/callback"
    last = _last_oauth_payload()
    if last:
        payload["last_oauth"] = last
    if payload.get("status") == "credentials_missing":
        payload["wizard"] = setup_wizard()
    elif payload.get("status") != "connected":
        payload["wizard"] = setup_wizard()
        payload["wizard"]["credentials_missing"] = False
    return payload


@router.post("/api/admin/integrations/gmail/client")
def gmail_save_client(
    payload: GmailClientIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    save_client(payload.client_id, payload.client_secret)
    audit(db, user.email, "gmail_oauth_client_saved", "client credentials stored outside git")
    return {
        "saved": True,
        "client_configured": True,
        "client_id_masked": masked_client_id(),
        "connected": False,
        "status": "authorization_required",
        "note": "Client credentials were stored. Gmail is not connected until Google authorization completes.",
    }


@router.post("/api/admin/integrations/gmail/client-json")
async def gmail_import_client_json(
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        payload = json.loads((await file.read()).decode("utf-8"))
        result = import_client_json(payload)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit(db, user.email, "gmail_oauth_client_imported", "json credentials stored outside git")
    result.update(
        {
            "client_id_masked": masked_client_id(),
            "connected": False,
            "status": "authorization_required",
        }
    )
    return result


def _start_authorization(request: Request, db: Session, actor: str, action: str) -> dict:
    started = begin_authorization()
    if not started.get("ready"):
        return {
            "ready": False,
            "connected": False,
            "status": "credentials_missing",
            "wizard": started.get("wizard") or setup_wizard(),
        }
    save_pending_state(started["state"], started["code_verifier"])
    record_oauth_event("authorization_started", "authorization started")
    audit(db, actor, action, "authorization started")
    return {
        "ready": True,
        "authorization_url": started["authorization_url"],
        "redirect_uri": started["redirect_uri"],
        "scopes": started["scopes"],
        "state_cookie": dump_oauth_state(started["state"], started["code_verifier"]),
    }


def _authorization_response(started: dict) -> JSONResponse:
    cookie = started.pop("state_cookie", None)
    response = JSONResponse(started)
    if cookie:
        response.set_cookie(STATE_COOKIE, cookie, httponly=True, samesite="lax", max_age=600)
    return response


@router.post("/api/admin/integrations/gmail/connect")
def gmail_connect(
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    started = _start_authorization(request, db, user.email, "gmail_oauth_connect")
    return _authorization_response(started)


@router.post("/api/admin/integrations/gmail/reauth")
def gmail_reauth(
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    started = _start_authorization(request, db, user.email, "gmail_oauth_reauth")
    return _authorization_response(started)


@router.post("/api/admin/integrations/gmail/disconnect")
def gmail_disconnect(
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    disconnect()
    audit(db, user.email, "gmail_oauth_disconnect", "tokens cleared")
    probe_gmail(db)
    return {"disconnected": True, "connected": False, "status": gmail_connection_status()["status"], "email": None}


@router.get("/oauth/gmail/callback")
def gmail_callback(
    request: Request,
    db: Session = Depends(get_db),
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
):
    def _redirect(flag: str, detail: str = "") -> RedirectResponse:
        target = "/admin?view=integrations&gmail=" + flag
        if detail:
            target += "&detail=" + quote(detail[:300])
        response = RedirectResponse(target, status_code=303)
        response.delete_cookie(STATE_COOKIE)
        return response

    if error:
        record_oauth_event("error", error, error)
        audit(db, "gmail-oauth", "gmail_oauth_callback", f"error:{error}")
        return _redirect("error", error)
    stored = load_oauth_state(request.cookies.get(STATE_COOKIE, ""))
    if (not stored or stored.get("state") != state) and state:
        stored = load_pending_state(state)
    if not stored or not code or not state or stored.get("state") != state:
        record_oauth_event("error", "invalid_state", "invalid_state")
        audit(db, "gmail-oauth", "gmail_oauth_callback", "invalid state")
        return _redirect("error", "invalid_state")
    try:
        result = exchange_code(code, stored["code_verifier"])
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)[:300]
        record_oauth_event("error", detail, detail)
        audit(db, "gmail-oauth", "gmail_oauth_callback", detail)
        clear_pending_state()
        return _redirect("error", detail)
    if not result.get("email"):
        record_oauth_event("error", "profile_email_missing", "profile_email_missing")
        audit(db, "gmail-oauth", "gmail_oauth_callback", "profile email missing")
        clear_pending_state()
        return _redirect("error", "profile_email_missing")
    clear_pending_state()
    record_oauth_event("connected", result["email"])
    audit(db, "gmail-oauth", "gmail_oauth_callback", f"connected:{result['email']}")
    return _redirect("connected")
