from __future__ import annotations

import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import EmailOutbox, IntegrationState


def gmail_configured() -> bool:
    s = get_settings()
    return bool(s.gmail_smtp_user and s.gmail_smtp_password and (s.gmail_from or s.gmail_smtp_user))


def queue_email(db: Session, to_address: str, subject: str, body: str) -> EmailOutbox:
    item = EmailOutbox(to_address=to_address, subject=subject, body=body, status="queued")
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def send_outbox_item(db: Session, item: EmailOutbox) -> EmailOutbox:
    settings = get_settings()
    if not gmail_configured():
        item.status = "queued_unconfigured"
        item.error = "Gmail SMTP credentials are not configured. Message stored locally and not sent."
        db.commit()
        db.refresh(item)
        _record_state(db, "unconfigured", item.error)
        return item

    message = EmailMessage()
    message["From"] = settings.gmail_from or settings.gmail_smtp_user
    message["To"] = item.to_address
    message["Subject"] = item.subject
    message.set_content(item.body)
    try:
        with smtplib.SMTP(settings.gmail_smtp_host, settings.gmail_smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
            smtp.send_message(message)
        item.status = "sent"
        item.error = ""
        item.sent_at = datetime.now(timezone.utc)
        _record_state(db, "ok", "SMTP send succeeded")
    except Exception as exc:  # noqa: BLE001 - surface the real SMTP error
        item.status = "failed"
        item.error = str(exc)
        _record_state(db, "error", str(exc))
    db.commit()
    db.refresh(item)
    return item


def probe_gmail(db: Session) -> dict:
    settings = get_settings()
    if not gmail_configured():
        detail = "Gmail SMTP is not configured."
        _record_state(db, "unconfigured", detail)
        return {"name": "gmail", "configured": False, "status": "unconfigured", "detail": detail}
    try:
        with smtplib.SMTP(settings.gmail_smtp_host, settings.gmail_smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
        detail = "SMTP login succeeded."
        _record_state(db, "ok", detail)
        return {"name": "gmail", "configured": True, "status": "ok", "detail": detail}
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)
        _record_state(db, "error", detail)
        return {"name": "gmail", "configured": True, "status": "error", "detail": detail}


def _record_state(db: Session, status: str, detail: str) -> None:
    row = db.query(IntegrationState).filter_by(name="gmail").first()
    if not row:
        row = IntegrationState(name="gmail")
        db.add(row)
    row.configured = gmail_configured()
    row.last_status = status
    row.last_detail = detail[:2000]
    row.last_checked_at = datetime.now(timezone.utc)
    db.commit()
