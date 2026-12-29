from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import AppNotification, InboundMessage, User
from backend.security import require_csrf, require_permission
from backend.services.committee_register import refresh_committee_register, register_file, register_status
from backend.services.gmail_monitor import (
    health_payload,
    inbound_dict,
    notification_dict,
    request_data_approval,
    request_send_approval,
    set_processing,
    sync_once,
)
from backend.services.windows_notify import load_notify_settings, notify_windows, save_notify_settings

router = APIRouter(prefix="/api/admin/inbox", tags=["inbox"])


class StatusIn(BaseModel):
    status: str


@router.get("/health")
def inbox_health(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    return health_payload(db)


@router.get("/excel")
def inbox_excel_status(user: User = Depends(require_permission("email"))):
    return register_status()


@router.get("/excel/download")
def inbox_excel_download(user: User = Depends(require_permission("email"))):
    path = register_file()
    if not path.exists():
        raise HTTPException(status_code=404, detail="سجل Excel غير موجود.")
    return FileResponse(
        path,
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.post("/excel/refresh")
def inbox_excel_refresh(request: Request, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    require_csrf(request)
    try:
        return refresh_committee_register(db, user.email)
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail="ملف Excel مقفل أو مفتوح لدى مستخدم آخر.") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"تعذر تحديث سجل Excel: {exc}") from exc


@router.post("/sync")
def inbox_sync(request: Request, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    require_csrf(request)
    return sync_once(db, force=True, notify=True)


@router.get("/messages")
def inbox_messages(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    rows = (
        db.query(InboundMessage)
        .filter(InboundMessage.processing_status != "ignored")
        .order_by(InboundMessage.id.desc())
        .limit(200)
        .all()
    )
    return {"messages": [inbound_dict(row) for row in rows], "email_sent": False}


@router.get("/messages/{inbound_id}")
def inbox_message(inbound_id: int, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    row = db.get(InboundMessage, inbound_id)
    if not row:
        raise HTTPException(status_code=404, detail="الرسالة غير موجودة.")
    return inbound_dict(row, include_body=True)


@router.post("/messages/{inbound_id}/approve-data")
def inbox_approve_data(
    inbound_id: int,
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        return request_data_approval(db, inbound_id, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/messages/{inbound_id}/reply-preview")
def inbox_reply_preview(inbound_id: int, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    row = db.get(InboundMessage, inbound_id)
    if not row:
        raise HTTPException(status_code=404, detail="الرسالة غير موجودة.")
    return {
        "id": row.id,
        "reply_status": row.reply_status,
        "reply_preview": row.reply_preview,
        "email_sent": False,
        "note_ar": "هذه معاينة فقط. لن يُرسل أي بريد تلقائياً.",
    }


@router.post("/messages/{inbound_id}/request-send")
def inbox_request_send(
    inbound_id: int,
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        return request_send_approval(db, inbound_id, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/messages/{inbound_id}/status")
def inbox_status(
    inbound_id: int,
    payload: StatusIn,
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        return set_processing(db, inbound_id, payload.status, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/notifications")
def list_notifications(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    ignored_ids = {
        row.id
        for row in db.query(InboundMessage).filter_by(processing_status="ignored").all()
    }
    rows = []
    unread = 0
    for row in db.query(AppNotification).order_by(AppNotification.id.desc()).limit(200).all():
        if row.inbound_id and row.inbound_id in ignored_ids:
            continue
        rows.append(row)
        if row.unread:
            unread += 1
        if len(rows) >= 100:
            break
    return {"unread": unread, "notifications": [notification_dict(row) for row in rows]}


@router.post("/notifications/{notification_id}/review")
def review_notification(
    notification_id: int,
    request: Request,
    user: User = Depends(require_permission("email")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(AppNotification, notification_id)
    if not row:
        raise HTTPException(status_code=404, detail="التنبيه غير موجود.")
    row.unread = False
    row.reviewed = True
    db.commit()
    return notification_dict(row)


@router.post("/notifications/test")
def test_notification(request: Request, user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    require_csrf(request)
    toast = notify_windows(enabled=True)
    note = AppNotification(
        kind="system_test",
        title_ar="اختبار تنبيه ويندوز",
        body_ar="تنبيه عام بدون محتوى الرسالة.",
        lock_screen_ar="وصلت رسالة مؤتمر جديدة وتحتاج إلى مراجعة المسؤول.",
        unread=True,
        windows_sent=bool(toast.get("ok")),
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return {"notification": notification_dict(note), "windows": toast, "email_sent": False}


class NotifySettingsIn(BaseModel):
    windows_enabled: bool = True
    play_sound: bool = False


@router.get("/notifications/settings")
def get_notify_settings(user: User = Depends(require_permission("email"))):
    return load_notify_settings()


@router.post("/notifications/settings")
def update_notify_settings(
    payload: NotifySettingsIn,
    request: Request,
    user: User = Depends(require_permission("email")),
):
    require_csrf(request)
    return save_notify_settings(payload.windows_enabled, payload.play_sound)
