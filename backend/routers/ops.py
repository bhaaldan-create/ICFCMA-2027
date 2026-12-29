from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import User
from backend.security import require_csrf, require_permission
from backend.services.conference_identity import load_identity, scan_identity
from backend.services.excel_sync import retry_queue, sync_thank_you
from backend.services.file_registry import load_registry, scan_registry
from backend.services.ops_center import (
    audit_log,
    classification_legend,
    dashboard_status,
    full_check,
    prepare_thank_you_drafts,
    sync_mail_preview,
    website_preview,
)
from backend.services.templates import load_catalog, render_template, scan_templates
from backend.services.gmail_reconcile import reconcile_battal

router = APIRouter(prefix="/api/admin/ops", tags=["ops"])


class RenderIn(BaseModel):
    body: str
    language: str = "ar"
    values: dict = {}


class ThankYouSyncIn(BaseModel):
    email: str
    orcid: str = ""
    mode: str = "manual_reconcile"


@router.get("/status")
def ops_status(user: User = Depends(require_permission("automation")), db: Session = Depends(get_db)):
    return dashboard_status(db)


@router.post("/scan")
def ops_scan(request: Request, user: User = Depends(require_permission("automation")), db: Session = Depends(get_db)):
    require_csrf(request)
    return full_check(db)


@router.get("/registry")
def ops_registry(user: User = Depends(require_permission("automation"))):
    return load_registry()


@router.post("/registry/scan")
def ops_registry_scan(request: Request, user: User = Depends(require_permission("automation"))):
    require_csrf(request)
    payload = scan_registry()
    payload["files"] = payload.get("files", [])[:50]
    return payload


@router.get("/identity")
def ops_identity(user: User = Depends(require_permission("automation"))):
    return load_identity()


@router.post("/identity/scan")
def ops_identity_scan(request: Request, user: User = Depends(require_permission("automation"))):
    require_csrf(request)
    return scan_identity()


@router.get("/templates")
def ops_templates(user: User = Depends(require_permission("email"))):
    return load_catalog()


@router.post("/templates/scan")
def ops_templates_scan(request: Request, user: User = Depends(require_permission("email"))):
    require_csrf(request)
    return scan_templates()


@router.post("/templates/render")
def ops_templates_render(payload: RenderIn, request: Request, user: User = Depends(require_permission("email"))):
    require_csrf(request)
    return render_template(payload.body, payload.values, payload.language)


@router.post("/mail/preview")
def ops_mail_preview(request: Request, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    require_csrf(request)
    return sync_mail_preview(db)


@router.get("/classifications")
def ops_classifications(user: User = Depends(require_permission("email"))):
    return classification_legend()


@router.post("/excel/sync-thank-you")
def ops_excel_sync(
    payload: ThankYouSyncIn,
    request: Request,
    user: User = Depends(require_permission("committees")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    return sync_thank_you(db, payload.email, payload.orcid, user.email, payload.mode)


@router.post("/excel/retry")
def ops_excel_retry(request: Request, user: User = Depends(require_permission("committees")), db: Session = Depends(get_db)):
    require_csrf(request)
    return retry_queue(db, user.email)


@router.get("/reconcile/battal")
def ops_reconcile_battal(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    return reconcile_battal(db)


@router.post("/thank-you/prepare")
def ops_prepare_thanks(request: Request, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    require_csrf(request)
    return prepare_thank_you_drafts(db)


@router.get("/website/preview")
def ops_website_preview(user: User = Depends(require_permission("cms")), db: Session = Depends(get_db)):
    return website_preview(db)


@router.get("/audit")
def ops_audit(user: User = Depends(require_permission("automation")), db: Session = Depends(get_db)):
    return {"events": audit_log(db)}
