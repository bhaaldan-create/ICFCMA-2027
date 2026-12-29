from __future__ import annotations

import imaplib
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import make_msgid

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import EmailOutbox, IntegrationState
from backend.services.gmail_oauth import (
    connected_email,
    explain_oauth_error,
    find_sent_message,
    last_oauth_event,
    last_probe,
    list_messages,
    oauth_connected,
    probe_oauth,
    save_last_probe,
    send_message,
    setup_wizard,
)


def smtp_configured() -> bool:
    s = get_settings()
    return bool(s.gmail_smtp_user and s.gmail_smtp_password and (s.gmail_from or s.gmail_smtp_user))


def gmail_configured() -> bool:
    return oauth_connected() or smtp_configured()


def gmail_connection_status() -> dict:
    if oauth_connected():
        payload = {
            "configured": True,
            "connected": True,
            "status": "connected",
            "email": connected_email(),
            "auth": "oauth",
            "scopes": [
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send",
            ],
        }
        probe = last_probe() or {}
        for key in (
            "inbox_status",
            "inbox_count",
            "inbox_preview",
            "send_status",
            "sent_status",
            "sent_count",
            "refresh_status",
        ):
            if probe.get(key) is not None:
                payload[key] = probe.get(key)
        if probe.get("scopes"):
            payload["scopes"] = probe.get("scopes")
        if probe.get("email"):
            payload["email"] = probe.get("email")
        return payload
    oauth = probe_oauth()
    if oauth["status"] in {"credentials_missing", "authorization_required", "error"}:
        return {
            "configured": False,
            "connected": False,
            "status": oauth["status"],
            "email": oauth.get("email"),
            "auth": "oauth",
            "detail": oauth.get("detail"),
            "redirect_uri": oauth.get("redirect_uri"),
            "client_configured": oauth["status"] != "credentials_missing",
            "wizard": _wizard_for_status(oauth["status"]),
            "last_oauth": _last_oauth_payload(),
        }
    if smtp_configured():
        return {
            "configured": True,
            "connected": False,
            "status": "configured",
            "email": get_settings().gmail_from or get_settings().gmail_smtp_user,
            "auth": "smtp",
        }
    return {
        "configured": False,
        "connected": False,
        "status": "credentials_missing",
        "email": None,
        "auth": "oauth",
        "wizard": setup_wizard(),
    }


def _wizard_for_status(status: str) -> dict:
    wizard = setup_wizard()
    wizard["credentials_missing"] = status == "credentials_missing"
    return wizard


def _last_oauth_payload() -> dict | None:
    last = last_oauth_event()
    if not last:
        return None
    error = last.get("error") or ""
    detail = last.get("detail") or ""
    if last.get("status") == "authorization_started":
        explained = explain_oauth_error("no_callback", "no_callback")
        error = "no_callback"
        detail = "authorization started and Google did not return to the application"
    else:
        explained = explain_oauth_error(error, detail)
    return {
        "status": last.get("status"),
        "detail": detail,
        "error": error,
        "at": last.get("at"),
        "error_ar": explained["error_ar"],
        "solution_ar": explained["solution_ar"],
    }


def queue_email(db: Session, to_address: str, subject: str, body: str) -> EmailOutbox:
    from backend.services.test_mode import guard_outgoing

    guard_outgoing(db, to_address)
    item = EmailOutbox(to_address=to_address, subject=subject, body=body, status="queued")
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def inbox_status() -> dict:
    if oauth_connected():
        try:
            messages = list_messages("in:inbox", limit=1)
            return {
                "configured": True,
                "status": "ok",
                "messages": len(messages),
                "email": connected_email(),
                "detail": "Gmail API inbox request succeeded.",
            }
        except Exception as exc:  # noqa: BLE001
            return {"configured": True, "status": "error", "detail": str(exc)}
    if not smtp_configured():
        return {
            "configured": False,
            "status": "unconfigured",
            "detail": "Gmail is not connected. Inbox reading is unavailable.",
        }
    settings = get_settings()
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
            imap.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
            imap.select("INBOX", readonly=True)
            status, data = imap.search(None, "ALL")
            count = len((data[0] or b"").split()) if status == "OK" else 0
        return {"configured": True, "status": "ok", "messages": count, "detail": "IMAP login succeeded."}
    except Exception as exc:  # noqa: BLE001
        return {"configured": True, "status": "error", "detail": str(exc)}


def read_inbox(limit: int = 10) -> dict:
    if oauth_connected():
        try:
            messages = list_messages("in:inbox", limit=limit)
            return {"configured": True, "status": "ok", "email": connected_email(), "messages": messages}
        except Exception as exc:  # noqa: BLE001
            return {"configured": True, "status": "error", "detail": str(exc), "messages": []}
    status = inbox_status()
    if status["status"] != "ok":
        return {**status, "messages": []}
    settings = get_settings()
    messages = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
        imap.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
        imap.select("INBOX", readonly=True)
        _, data = imap.search(None, "ALL")
        ids = (data[0] or b"").split()[-limit:]
        for msg_id in ids:
            _, payload = imap.fetch(msg_id, "(RFC822.HEADER)")
            raw = payload[0][1] if payload and payload[0] else b""
            messages.append({"id": msg_id.decode(), "header": raw.decode("utf-8", errors="replace")[:2000]})
    return {"configured": True, "status": "ok", "messages": messages}


def lookup_gmail_sent_id(to_address: str, subject: str) -> dict:
    if oauth_connected():
        try:
            found = find_sent_message(to_address, subject)
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "gmail_message_id": None, "rfc_message_id": None, "detail": str(exc)}
        if found:
            return {
                "status": "ok",
                "gmail_message_id": found.get("id"),
                "rfc_message_id": found.get("message_id"),
            }
        return {"status": "not_found", "gmail_message_id": None, "rfc_message_id": None}
    settings = get_settings()
    if not smtp_configured():
        return {"status": "unconfigured", "gmail_message_id": None, "rfc_message_id": None}
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
            imap.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
            sent_box = "[Gmail]/Sent Mail"
            typ, boxes = imap.list()
            if typ == "OK":
                for raw in boxes or []:
                    line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                    if "\\Sent" in line:
                        sent_box = line.rsplit(" ", 1)[-1].strip('"')
                        break
            imap.select(f'"{sent_box}"', readonly=True)
            status, data = imap.search(None, "TO", to_address)
            ids = (data[0] or b"").split() if status == "OK" else []
            for msg_id in reversed(ids[-15:]):
                fetched_status, payload = imap.fetch(msg_id, "(X-GM-MSGID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT TO)])")
                if fetched_status != "OK" or not payload:
                    continue
                meta = payload[0][0].decode("utf-8", errors="replace") if isinstance(payload[0], tuple) else ""
                header = payload[0][1].decode("utf-8", errors="replace") if isinstance(payload[0], tuple) else ""
                if subject and subject not in header and subject not in meta:
                    continue
                gmail_id = ""
                marker = "X-GM-MSGID "
                if marker in meta:
                    gmail_id = meta.split(marker, 1)[1].split()[0].strip()
                rfc_id = ""
                for line in header.splitlines():
                    if line.lower().startswith("message-id:"):
                        rfc_id = line.split(":", 1)[1].strip()
                if gmail_id or rfc_id:
                    return {
                        "status": "ok",
                        "gmail_message_id": gmail_id or None,
                        "rfc_message_id": rfc_id or None,
                    }
        return {"status": "not_found", "gmail_message_id": None, "rfc_message_id": None}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "gmail_message_id": None, "rfc_message_id": None, "detail": str(exc)}


def _local_duplicate(db: Session, item: EmailOutbox) -> EmailOutbox | None:
    return (
        db.query(EmailOutbox)
        .filter(
            EmailOutbox.to_address == item.to_address,
            EmailOutbox.subject == item.subject,
            EmailOutbox.status.in_(["sent", "sent_unverified", "duplicate_prevented"]),
            EmailOutbox.id != item.id,
        )
        .order_by(EmailOutbox.id.desc())
        .first()
    )


def send_outbox_item(db: Session, item: EmailOutbox) -> EmailOutbox:
    from backend.services.templates import unresolved_placeholders
    from backend.services.test_mode import guard_outgoing, note_send_result

    guard_outgoing(db, item.to_address)
    item.gmail_message_id = item.gmail_message_id or ""
    leftover = unresolved_placeholders(f"{item.subject}\n{item.body}")
    if leftover:
        item.status = "failed"
        item.error = "Unresolved placeholders: " + ", ".join(leftover)
        db.commit()
        db.refresh(item)
        return item
    if item.status in {"sent", "sent_unverified", "duplicate_prevented"}:
        item.error = "Message was already sent. Delivery was not retried."
        db.commit()
        db.refresh(item)
        return item
    duplicate = _local_duplicate(db, item)
    if duplicate:
        item.status = "duplicate_prevented"
        item.error = "A matching message was already sent. Delivery was not retried."
        item.gmail_message_id = getattr(duplicate, "gmail_message_id", None)
        db.commit()
        db.refresh(item)
        _record_state(db, "ok", item.error)
        return item
    if oauth_connected():
        try:
            result = send_message(item.to_address, item.subject, item.body)
            item.gmail_message_id = result.get("gmail_message_id") or ""
            item.thread_id = result.get("thread_id") or ""
            item.sent_at = datetime.now(timezone.utc)
            if result.get("status") == "duplicate_prevented":
                item.status = "duplicate_prevented"
                item.error = "Gmail SENT already contains this recipient and subject. Delivery was not retried."
                _record_state(db, "ok", f"Duplicate prevented. Gmail SENT id: {item.gmail_message_id}")
            elif result.get("gmail_message_id"):
                item.status = "sent"
                item.error = ""
                _record_state(db, "ok", f"Gmail API send succeeded. Gmail SENT id: {item.gmail_message_id}")
            else:
                item.status = "sent_unverified"
                item.error = "Gmail accepted the message, but the Gmail SENT message ID was not found."
                _record_state(db, "error", item.error)
            note_send_result(
                db,
                to_address=item.to_address,
                subject=item.subject,
                status=item.status,
                gmail_message_id=item.gmail_message_id or "",
                thread_id=item.thread_id or "",
            )
        except Exception as exc:  # noqa: BLE001
            item.status = "failed"
            item.error = str(exc)
            _record_state(db, "error", str(exc))
        db.commit()
        db.refresh(item)
        return item
    settings = get_settings()
    if not smtp_configured():
        item.status = "queued_unconfigured"
        item.error = "Gmail is not connected. Message stored locally and not sent."
        db.commit()
        db.refresh(item)
        _record_state(db, "unconfigured", item.error)
        return item

    message = EmailMessage()
    message["From"] = settings.gmail_from or settings.gmail_smtp_user
    message["To"] = item.to_address
    message["Subject"] = item.subject
    message["Message-ID"] = make_msgid(domain="icfcma.local")
    message.set_content(item.body)
    try:
        with smtplib.SMTP(settings.gmail_smtp_host, settings.gmail_smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
            smtp.send_message(message)
        item.status = "sent"
        item.error = ""
        item.sent_at = datetime.now(timezone.utc)
        sent = lookup_gmail_sent_id(item.to_address, item.subject)
        gmail_id = sent.get("gmail_message_id") or sent.get("rfc_message_id") or ""
        item.gmail_message_id = gmail_id or ""
        if gmail_id:
            item.error = ""
            _record_state(db, "ok", f"SMTP send succeeded. Gmail SENT id: {gmail_id}")
        else:
            item.status = "sent_unverified"
            item.error = "SMTP accepted the message, but the Gmail SENT message ID was not found."
            _record_state(db, "error", item.error)
        note_send_result(
            db,
            to_address=item.to_address,
            subject=item.subject,
            status=item.status,
            gmail_message_id=item.gmail_message_id or "",
            thread_id=getattr(item, "thread_id", "") or "",
        )
    except Exception as exc:  # noqa: BLE001 - surface the real SMTP error
        item.status = "failed"
        item.error = str(exc)
        _record_state(db, "error", str(exc))
    db.commit()
    db.refresh(item)
    return item


def probe_gmail(db: Session) -> dict:
    if oauth_connected() or not smtp_configured():
        result = probe_oauth()
        status = result["status"]
        if status == "connected":
            _record_state(db, "ok", result.get("detail") or "Gmail OAuth connected.")
            payload = {
                "name": "gmail",
                "configured": True,
                "connected": True,
                "status": "connected",
                "email": result.get("email"),
                "detail": result.get("detail"),
                "auth": "oauth",
                "scopes": result.get("scopes"),
                "inbox_status": result.get("inbox_status"),
                "inbox_count": result.get("inbox_count"),
                "inbox_preview": result.get("inbox_preview"),
                "send_status": result.get("send_status"),
                "sent_status": result.get("sent_status"),
                "sent_count": result.get("sent_count"),
                "refresh_status": result.get("refresh_status"),
            }
            save_last_probe(payload)
            return payload
        if smtp_configured() and status != "connected":
            pass
        else:
            mapped = "unconfigured" if status in {"credentials_missing", "authorization_required"} else status
            _record_state(db, mapped, result.get("detail") or status)
            return {
                "name": "gmail",
                "configured": False,
                "connected": False,
                "status": status,
                "email": result.get("email"),
                "detail": result.get("detail"),
                "auth": "oauth",
                "wizard": result.get("wizard"),
                "redirect_uri": result.get("redirect_uri"),
            }
    settings = get_settings()
    try:
        with smtplib.SMTP(settings.gmail_smtp_host, settings.gmail_smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(settings.gmail_smtp_user, settings.gmail_smtp_password)
        detail = "SMTP login succeeded."
        _record_state(db, "ok", detail)
        return {"name": "gmail", "configured": True, "status": "ok", "detail": detail, "auth": "smtp"}
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)
        _record_state(db, "error", detail)
        return {"name": "gmail", "configured": True, "status": "error", "detail": detail, "auth": "smtp"}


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
