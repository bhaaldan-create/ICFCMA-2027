from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import User
from backend.security import require_csrf, require_permission
from backend.services.test_mode import (
    admin_status,
    build_test001_message,
    prepare_test_only_preview,
    prepare_thank_you_preview,
    read_workbook_rows,
    save_config,
    send_test001,
)

router = APIRouter(tags=["test-mode"])


class ToggleIn(BaseModel):
    enabled: bool


@router.get("/api/admin/test-mode")
def get_test_mode(user: User = Depends(require_permission("email"))):
    return admin_status()


@router.post("/api/admin/test-mode")
def set_test_mode(
    payload: ToggleIn,
    request: Request,
    user: User = Depends(require_permission("admin")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    config = save_config(payload.enabled, actor=user.email)
    audit(db, user.email, "test_mode_toggle", "enabled" if payload.enabled else "disabled")
    return {**admin_status(), "saved": config}


@router.post("/api/admin/test-mode/prepare-thank-you")
def prepare_test_thank_you(
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    preview = prepare_thank_you_preview()
    audit(db, user.email, "test_mode_prepare_thank_you", preview.get("status") or "")
    return {
        **preview,
        "workbook_rows": read_workbook_rows(),
        "email_sent": False,
        "approval_created": False,
    }


@router.post("/api/admin/test-mode/prepare-test-message")
def prepare_test_message(
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    preview = prepare_test_only_preview()
    audit(db, user.email, "test_mode_prepare_test_message", preview.get("status") or "")
    return {
        **preview,
        "workbook_rows": read_workbook_rows(),
        "email_sent": False,
        "approval_created": False,
    }


@router.post("/api/admin/test-mode/send-test-001")
def send_test_001(
    request: Request,
    user: User = Depends(require_permission("admin")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    preview = build_test001_message()
    result = send_test001(db, actor=user.email)
    return {
        **preview,
        **result,
        "workbook_rows": result.get("workbook_rows") or read_workbook_rows(),
    }
