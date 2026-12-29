from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import BackupRecord, EmailOutbox, McpAccessToken, McpClient, User
from backend.security import hash_token, new_secret, require_csrf, require_permission
from backend.services.oauth import issue_access_token
from backend.services.backup import create_backup, restore_backup
from backend.services.edas import edas_status, export_edas_csv, export_edas_members, import_edas_csv
from backend.services.gmail import gmail_connection_status, probe_gmail, queue_email, read_inbox, send_outbox_item
from backend.services.ollama import generate, ollama_status
from backend.services.scholarly import lookup_crossref, lookup_orcid, lookup_scopus, search_crossref_title
from backend.config import get_settings

router = APIRouter(prefix="/api/admin", tags=["integrations"])


class EmailIn(BaseModel):
    to_address: EmailStr
    subject: str
    body: str
    send_now: bool = False


class QueryIn(BaseModel):
    query: str


class DoiIn(BaseModel):
    doi: str


class OrcidIn(BaseModel):
    orcid: str


class PromptIn(BaseModel):
    prompt: str
    system: str = "You are assisting the ICFCMA 2027 conference secretariat. Do not invent facts."


class McpClientIn(BaseModel):
    name: str = "ChatGPT"


@router.get("/integrations")
def integration_overview(user: User = Depends(require_permission("integrations")), db: Session = Depends(get_db)):
    settings = get_settings()
    return {
        "gmail": gmail_connection_status(),
        "edas": edas_status(db),
        "scopus": {
            "configured": bool(settings.scopus_api_key),
            "status": "configured" if settings.scopus_api_key else "unconfigured",
        },
        "orcid": {"configured": True, "status": "public_api", "note": "Public ORCID reads do not require a client secret."},
        "crossref": {"configured": True, "status": "public_api", "mailto": settings.crossref_mailto},
        "ollama": ollama_status(db),
        "mcp": {"endpoint": "/mcp", "auth": "bearer"},
    }


@router.post("/integrations/gmail/probe")
def gmail_probe(request: Request, user: User = Depends(require_permission("integrations")), db: Session = Depends(get_db)):
    require_csrf(request)
    result = probe_gmail(db)
    audit(db, user.email, "gmail_probe", result["status"])
    return result


@router.post("/integrations/scopus")
def scopus_search(
    payload: QueryIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    return lookup_scopus(payload.query, db)


@router.post("/integrations/orcid")
def orcid_lookup(
    payload: OrcidIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    return lookup_orcid(payload.orcid, db)


@router.post("/integrations/crossref")
def crossref_lookup(
    payload: DoiIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    return lookup_crossref(payload.doi, db)


@router.post("/integrations/crossref/search")
def crossref_search(
    payload: QueryIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    return search_crossref_title(payload.query, db)


@router.post("/integrations/ollama")
def ollama_generate(
    payload: PromptIn,
    request: Request,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    result = generate(payload.prompt, payload.system)
    audit(db, user.email, "ollama_generate", result.get("status", ""))
    return result


@router.post("/integrations/edas/import")
async def edas_import(
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    content = (await file.read()).decode("utf-8-sig")
    result = import_edas_csv(db, file.filename or "edas.csv", content, user)
    audit(db, user.email, "edas_import", f"{result['imported']} rows")
    return result


@router.get("/integrations/edas/export")
def edas_export(user: User = Depends(require_permission("integrations")), db: Session = Depends(get_db)):
    csv_text = export_edas_csv(db)
    audit(db, user.email, "edas_export", "local spreadsheet export")
    return {
        "filename": "icfcma-edas-export.csv",
        "csv": csv_text,
        "source": "local_database",
        "note": "Exported from this database. No live EDAS API call was made.",
    }


@router.get("/integrations/edas/members")
def edas_member_export(
    member_id: int | None = None,
    user: User = Depends(require_permission("integrations")),
    db: Session = Depends(get_db),
):
    result = export_edas_members(db, member_id)
    audit(db, user.email, "edas_member_export", f"count={result['count']}")
    return result


@router.get("/integrations/gmail/inbox")
def gmail_inbox(user: User = Depends(require_permission("integrations")), db: Session = Depends(get_db)):
    result = read_inbox()
    audit(db, user.email, "gmail_inbox", result.get("status", ""))
    return result


@router.post("/email")
def create_email(
    payload: EmailIn,
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    item = queue_email(db, payload.to_address, payload.subject, payload.body)
    if payload.send_now:
        item = send_outbox_item(db, item)
    return {
        "id": item.id,
        "status": item.status,
        "error": item.error,
        "note": "If Gmail is not configured, the message stays queued locally and is not reported as sent.",
    }


@router.get("/email")
def list_email(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    rows = db.query(EmailOutbox).order_by(EmailOutbox.id.desc()).limit(100).all()
    return {
        "messages": [
            {"id": r.id, "to": r.to_address, "subject": r.subject, "status": r.status, "error": r.error} for r in rows
        ]
    }


@router.post("/backups")
def backup_now(request: Request, user: User = Depends(require_permission("backups")), db: Session = Depends(get_db)):
    require_csrf(request)
    record = create_backup(db, user.email)
    audit(db, user.email, "backup_create", record.filename)
    return {"id": record.id, "filename": record.filename, "size_bytes": record.size_bytes}


@router.get("/backups")
def list_backups(user: User = Depends(require_permission("backups")), db: Session = Depends(get_db)):
    rows = db.query(BackupRecord).order_by(BackupRecord.id.desc()).all()
    return {
        "backups": [
            {"id": r.id, "filename": r.filename, "size_bytes": r.size_bytes, "created_at": r.created_at.isoformat()}
            for r in rows
        ]
    }


@router.post("/backups/{filename}/restore")
def backup_restore(
    filename: str,
    request: Request,
    user: User = Depends(require_permission("backups")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        result = restore_backup(db, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return result


@router.post("/mcp/clients")
def create_mcp_client(
    payload: McpClientIn,
    request: Request,
    user: User = Depends(require_permission("mcp")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    client_id = "icfcma_" + new_secret()[:16]
    client_secret = new_secret()
    row = McpClient(
        name=payload.name,
        client_id=client_id,
        client_secret_hash=hash_token(client_secret),
        scopes="conference:read conference:write committees:write cms:write email:write approvals:read",
        redirect_uris='["https://chatgpt.com/connector_platform_oauth_redirect"]',
        token_endpoint_auth_method="client_secret_post",
    )
    db.add(row)
    db.commit()
    token = issue_access_token(db, client_id, row.scopes, "")
    audit(db, user.email, "mcp_client_create", client_id)
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "access_token": token["access_token"],
        "token_type": "Bearer",
        "expires_in": token["expires_in"],
        "scope": token["scope"],
        "endpoint": "/mcp",
        "note": "Store these values now. Secrets are not shown again.",
    }


@router.get("/mcp/clients")
def list_mcp_clients(user: User = Depends(require_permission("mcp")), db: Session = Depends(get_db)):
    rows = db.query(McpClient).all()
    return {
        "clients": [
            {"id": r.id, "name": r.name, "client_id": r.client_id, "scopes": r.scopes, "is_active": r.is_active}
            for r in rows
        ]
    }


def _revoke_client(db: Session, row: McpClient, actor: str) -> None:
    row.is_active = False
    row.token_hash = ""
    db.query(McpAccessToken).filter_by(client_id=row.client_id).delete()
    audit(db, actor, "mcp_client_revoke", row.client_id)


@router.post("/mcp/clients/revoke-all")
def revoke_all_mcp_clients(
    request: Request,
    user: User = Depends(require_permission("mcp")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    rows = db.query(McpClient).filter_by(is_active=True).all()
    for row in rows:
        _revoke_client(db, row, user.email)
    db.commit()
    return {"revoked": len(rows), "active": 0}


@router.post("/mcp/clients/{client_id}/revoke")
def revoke_mcp_client(
    client_id: str,
    request: Request,
    user: User = Depends(require_permission("mcp")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.query(McpClient).filter_by(client_id=client_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="MCP client not found")
    _revoke_client(db, row, user.email)
    db.commit()
    return {"revoked": True, "client_id": client_id, "is_active": False}
