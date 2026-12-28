from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.db import get_session_factory
from backend.models import (
    AppNotification,
    ApprovalRequest,
    CommitteeMember,
    GmailSyncState,
    InboundMessage,
    Publisher,
)
from backend.services.approvals import create_approval
from backend.services.excel_sync import find_register_row, sync_member_fields
from backend.services.gmail_oauth import (
    connected_email,
    current_history_id,
    get_monitor_message,
    list_history,
    list_message_ids,
    oauth_connected,
)
from backend.services.committee_mail import EMAIL_RE
from backend.services.mail_classify import (
    classify_message,
    extract_orcid,
    parse_from,
    proposed_action_ar,
    proposed_updates,
    summary_ar,
)
from backend.services.templates import load_catalog
from backend.services.windows_notify import notify_windows

CHECK_SECONDS = 120
BACKFILL_VERSION = 4
LOCK_NAME = "gmail-monitor.lock"
_last_tick = 0.0
_lock_handle = None
CONFERENCE_MARKERS = (
    "icfcma",
    "2027 international conference",
    "شكر وتقدير على عضوية اللجنة العلمية",
    "دعوة إلى عضوية اللجنة العلمية",
    "invitation to join the scientific committee",
    "invitation to the scientific committee",
    "scientific committee invitation",
    "تحرير مجلد المؤتمر",
)
IDENTITY_MARKERS = (
    "icfcma",
    "al-maarif",
    "almaarif",
    "جامعة المعارف",
    "2027 international conference",
)
OTHER_CONFERENCE_MARKERS = (
    "daset",
    "icsbt",
    "icbdt",
    "icabep",
    "confmanage",
    "journal of governance and regulation",
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def lock_path():
    return get_settings().data_dir / LOCK_NAME


def acquire_monitor_lock() -> bool:
    global _lock_handle
    if _lock_handle:
        return True
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    _lock_handle = handle
    return True


def release_monitor_lock() -> None:
    global _lock_handle
    if not _lock_handle:
        return
    try:
        if os.name == "nt":
            import msvcrt

            _lock_handle.seek(0)
            msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(_lock_handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    _lock_handle.close()
    _lock_handle = None


def get_state(db: Session) -> GmailSyncState:
    row = db.get(GmailSyncState, 1)
    if not row:
        row = GmailSyncState(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _error_ar(exc: Exception | str) -> str:
    text = str(exc)
    lower = text.lower()
    if "401" in text or "invalid_grant" in lower or "token" in lower:
        return "انتهت صلاحية تفويض Gmail أو رُفض الرمز. أعد ربط الحساب من التكامل والخدمات."
    if "429" in text or "quota" in lower or "rate" in lower:
        return "تجاوز طلب Gmail الحصة المسموحة. ستُعاد المحاولة بعد تهدئة قصيرة."
    if "timed out" in lower or "timeout" in lower or "connect" in lower or "network" in lower:
        return "انقطع الاتصال بـ Gmail. المراقبة ستستأنف تلقائياً عند عودة الشبكة."
    if "not connected" in lower:
        return "Gmail غير مربوط. المراقبة التلقائية متوقفة حتى يكتمل التفويض."
    return "فشلت مزامنة البريد: " + text[:300]


def _is_delivery_failure(message: dict) -> bool:
    subject = (message.get("subject") or "").lower()
    sender = (message.get("from") or "").lower()
    return "mailer-daemon" in sender or "postmaster" in sender or "delivery" in subject or "undeliver" in subject


def current_check_seconds() -> int:
    from backend.services.test_mode import check_seconds

    return check_seconds()


def _conference_identity(message: dict) -> bool:
    blob = f"{message.get('subject') or ''}\n{message.get('body') or ''}\n{message.get('snippet') or ''}"
    lower = blob.lower()
    if any(marker in lower or marker in blob for marker in CONFERENCE_MARKERS):
        return True
    identity = any(marker in lower or marker in blob for marker in IDENTITY_MARKERS)
    if identity and any(token in lower or token in blob for token in ("scientific committee", "اللجنة العلمية", "لجنة علمية", "guest editor", "special issue")):
        return True
    if "university of al-maarif" in lower and any(token in lower for token in ("committee", "conference", "review", "2027")):
        return True
    if "جامعة المعارف" in blob and any(token in blob for token in ("لجنة", "مؤتمر", "تحكيم", "ICFCMA", "2027")):
        return True
    return False


def _conference_related(db: Session, message: dict) -> bool:
    _from_name, from_email = parse_from(message.get("from") or "")
    labels = set(message.get("labelIds") or [])
    if "DRAFT" in labels:
        return False
    delivery = _is_delivery_failure(message)
    if "SENT" in labels and "INBOX" not in labels and not delivery:
        return False
    organizer = (connected_email() or "").strip().lower()
    if from_email and organizer and from_email == organizer and not delivery:
        return False
    blob = f"{message.get('subject') or ''}\n{message.get('body') or ''}\n{message.get('snippet') or ''}"
    lower = blob.lower()
    identity = _conference_identity(message)
    if any(marker in lower for marker in OTHER_CONFERENCE_MARKERS) and "icfcma" not in lower and "المعارف" not in blob and "al-maarif" not in lower:
        return False
    if identity:
        return True
    return False


def _match_member(db: Session, from_email: str, body: str) -> CommitteeMember | None:
    if from_email:
        row = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(from_email)).first()
        if row:
            return row
    orcid = extract_orcid(body)
    if orcid:
        rows = db.query(CommitteeMember).filter(CommitteeMember.orcid == orcid).all()
        if len(rows) == 1:
            return rows[0]
    return None


def _excel_status(member: CommitteeMember | None) -> str:
    if not member:
        return "unmatched"
    found = find_register_row(email=member.email or "", orcid=member.orcid or "")
    if found.get("found"):
        return "matched"
    if found.get("error_ar"):
        return "missing_register"
    return "not_found"


def _reply_preview(classification: str, member: CommitteeMember | None) -> tuple[str, str]:
    catalog = load_catalog()
    mapping = {
        "committee_acceptance": "02",
        "reviewer_acceptance": "03",
        "request_for_information": "01",
        "paper_submission": "06",
        "publisher_response": "12",
    }
    code = mapping.get(classification)
    if not code:
        return "", "no_template_needed"
    category = next((item for item in catalog.get("categories") or [] if item.get("code") == code), None)
    if not category or category.get("status") != "approved":
        return (
            "لا يوجد نموذج رسمي معتمد لهذه الفئة. لن يُختلق نص رسمي ولن يُرسل أي بريد.",
            "missing_official_template",
        )
    approved = next((item for item in category.get("templates") or [] if item.get("approval_status") == "approved"), None)
    if not approved:
        return (
            "لا يوجد نموذج رسمي معتمد لهذه الفئة. لن يُختلق نص رسمي ولن يُرسل أي بريد.",
            "missing_official_template",
        )
    preview = approved.get("preview") or ""
    if member and member.name_en:
        preview = preview.replace("{{full_name_en}}", member.name_en)
    return preview, "draft_ready"


def reclassify_pending(db: Session) -> int:
    changed = 0
    rows = db.query(InboundMessage).filter_by(processing_status="pending_review").all()
    for row in rows:
        classified = classify_message(row.subject, row.body_text, row.from_email, use_ollama=False)
        if classified["classification"] == row.classification:
            continue
        row.classification = classified["classification"]
        row.classification_ar = classified["classification_ar"]
        row.summary_ar = summary_ar(classified["classification"], row.from_name, row.subject)
        row.proposed_action_ar = proposed_action_ar(classified["classification"], bool(row.member_id))
        member = db.get(CommitteeMember, row.member_id) if row.member_id else None
        member_data = {"participation_role": member.participation_role, "email": member.email} if member else None
        row.proposed_updates_json = json.dumps(proposed_updates(classified["classification"], row.body_text, member_data), ensure_ascii=False)
        preview, reply_status = _reply_preview(classified["classification"], member)
        row.reply_preview = preview
        row.reply_status = reply_status
        changed += 1
    if changed:
        db.commit()
    return changed


def record_inbound(db: Session, message: dict, notify: bool = True) -> InboundMessage | None:
    gmail_id = message.get("id") or ""
    if not gmail_id:
        return None
    existing = db.query(InboundMessage).filter_by(gmail_message_id=gmail_id).first()
    if existing:
        return existing
    from backend.services.test_mode import TEST_RECIPIENT, is_enabled

    test_reply = is_enabled() and parse_from(message.get("from") or "")[1] == TEST_RECIPIENT
    if not test_reply and not _conference_related(db, message):
        return None
    from_name, from_email = parse_from(message.get("from") or "")
    body = message.get("body") or ""
    classified = classify_message(message.get("subject") or "", body, from_email, use_ollama=notify)
    member = _match_member(db, from_email, body)
    member_data = None
    if member:
        member_data = {
            "participation_role": member.participation_role,
            "email": member.email,
        }
    updates = proposed_updates(classified["classification"], body, member_data)
    preview, reply_status = _reply_preview(classified["classification"], member)
    received = message.get("received_at")
    if isinstance(received, str):
        try:
            received = parsedate_to_datetime(received)
        except (TypeError, ValueError):
            received = None
    row = InboundMessage(
        gmail_message_id=gmail_id,
        thread_id=message.get("threadId") or "",
        from_raw=message.get("from") or "",
        from_email=from_email,
        from_name=from_name or (member.name_en if member else ""),
        subject=message.get("subject") or "",
        received_at=received or utcnow(),
        snippet=(message.get("snippet") or body)[:500],
        body_text=body[:8000],
        classification=classified["classification"],
        classification_ar=classified["classification_ar"],
        summary_ar=summary_ar(classified["classification"], from_name or (member.name_ar if member else ""), message.get("subject") or ""),
        proposed_action_ar=proposed_action_ar(classified["classification"], bool(member)),
        processing_status="pending_review",
        excel_status=_excel_status(member),
        thank_you_status=member.thank_you_status if member else "unknown",
        member_id=member.id if member else None,
        university=(member.affiliation_ar or member.affiliation_en) if member else "",
        proposed_updates_json=json.dumps(updates, ensure_ascii=False),
        reply_preview=preview,
        reply_status=reply_status,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    note = AppNotification(
        inbound_id=row.id,
        kind="inbound_mail",
        title_ar="رسالة مؤتمر جديدة",
        body_ar=row.classification_ar + " · " + (row.from_name or row.from_email or "مرسل غير معروف"),
        lock_screen_ar="وصلت رسالة مؤتمر جديدة وتحتاج إلى مراجعة المسؤول.",
        unread=True,
        reviewed=False,
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    if notify:
        toast = notify_windows(
            enabled=True,
            launch_url=f"http://127.0.0.1:8080/admin?view=inbox&id={row.id}&lang=ar",
        )
        note.windows_sent = bool(toast.get("ok"))
        db.commit()
    audit(db, "gmail_monitor", "inbound_recorded", f"{gmail_id}:{row.classification}")
    return row


def _history_message_ids(start_history_id: str) -> tuple[str, list[str], str]:
    ids: list[str] = []
    page = ""
    latest = start_history_id
    while True:
        result = list_history(start_history_id, page)
        code = result.get("status_code")
        payload = result.get("payload") or {}
        if code == 404:
            return "", [], "expired"
        if code == 429:
            return latest, ids, "quota"
        if code != 200:
            raise ValueError(f"Gmail history request failed: HTTP {code}")
        latest = str(payload.get("historyId") or latest)
        for history in payload.get("history") or []:
            for added in history.get("messagesAdded") or []:
                message = added.get("message") or {}
                if message.get("id"):
                    ids.append(message["id"])
        page = payload.get("nextPageToken") or ""
        if not page:
            break
    return latest, ids, "ok"


def _retire_non_incoming(db: Session) -> int:
    organizer = (connected_email() or "").strip().lower()
    retired = 0
    rows = db.query(InboundMessage).filter(InboundMessage.processing_status != "ignored").all()
    for row in rows:
        if organizer and (row.from_email or "").lower() != organizer:
            continue
        try:
            full = get_monitor_message(row.gmail_message_id)
        except Exception:
            continue
        labels = set(full.get("labelIds") or [])
        if "DRAFT" in labels or ("SENT" in labels and "INBOX" not in labels):
            row.processing_status = "ignored"
            retired += 1
    if retired:
        db.commit()
    return retired


def _backfill(db: Session) -> int:
    emails = [row.email.strip() for row in db.query(CommitteeMember).all() if (row.email or "").strip()]
    recorded = 0
    seen: set[str] = set()
    queries = [
        "in:inbox icfcma",
        'in:inbox "scientific committee"',
        'in:inbox "اللجنة العلمية"',
        'in:inbox "2027 international conference"',
        "in:inbox from:mailer-daemon",
    ]
    for index in range(0, len(emails), 8):
        batch = emails[index : index + 8]
        queries.append("in:inbox (" + " OR ".join(f"from:{email}" for email in batch) + ")")
    for query in queries:
        try:
            message_ids = list_message_ids(query, limit=100)
        except Exception:
            continue
        for gmail_id in message_ids:
            if not gmail_id or gmail_id in seen:
                continue
            seen.add(gmail_id)
            if db.query(InboundMessage).filter_by(gmail_message_id=gmail_id).first():
                continue
            try:
                full = get_monitor_message(gmail_id)
            except Exception:
                continue
            if record_inbound(db, full, notify=False):
                recorded += 1
    _retire_non_incoming(db)
    _retire_unrelated(db)
    return recorded


def _retire_unrelated(db: Session) -> int:
    retired = 0
    rows = db.query(InboundMessage).filter_by(processing_status="pending_review").all()
    for row in rows:
        fake = {
            "from": row.from_raw or row.from_email,
            "subject": row.subject or "",
            "body": row.body_text or "",
            "snippet": row.snippet or "",
            "labelIds": ["INBOX"],
        }
        from backend.services.test_mode import TEST_RECIPIENT, is_enabled

        if is_enabled() and (row.from_email or "").lower() == TEST_RECIPIENT:
            continue
        if not _conference_related(db, fake):
            row.processing_status = "ignored"
            retired += 1
            for note in db.query(AppNotification).filter_by(inbound_id=row.id, unread=True).all():
                note.unread = False
                note.reviewed = True
    if retired:
        db.commit()
    return retired


def _sync_test_replies(db: Session, notify: bool = True) -> int:
    from backend.services.test_mode import TEST_RECIPIENT, is_enabled, load_state, record_test_reply

    if not is_enabled():
        return 0
    recorded = 0
    state = load_state()
    thread_id = (state.get("thread_id") or "").strip()
    query = f"in:inbox from:{TEST_RECIPIENT}"
    try:
        message_ids = list_message_ids(query, limit=20)
    except Exception:
        return 0
    for gmail_id in message_ids:
        if db.query(InboundMessage).filter_by(gmail_message_id=gmail_id).first():
            continue
        try:
            full = get_monitor_message(gmail_id)
        except Exception:
            continue
        if thread_id and (full.get("threadId") or "") != thread_id:
            continue
        row = record_inbound(db, full, notify=notify)
        if not row:
            continue
        recorded += 1
        replied_at = row.received_at.isoformat() if row.received_at else utcnow().isoformat()
        record_test_reply(gmail_message_id=gmail_id, replied_at=replied_at)
        audit(db, "test_mode", "test_reply_recorded", f"{gmail_id}:{thread_id or 'no-thread'}")
    return recorded


def sync_once(db: Session, force: bool = False, notify: bool = True) -> dict:
    state = get_state(db)
    now = utcnow()
    backoff = _aware(state.backoff_until)
    if backoff and backoff > now and not force:
        return health_payload(db)
    last_attempt = _aware(state.last_attempt_at)
    interval = current_check_seconds()
    if last_attempt and not force and (now - last_attempt).total_seconds() < interval:
        return health_payload(db)
    state.last_attempt_at = now
    state.monitoring_status = "running"
    state.next_check_at = now + timedelta(seconds=interval)
    db.commit()
    if not oauth_connected():
        state.monitoring_status = "error"
        state.failed_attempts = (state.failed_attempts or 0) + 1
        state.last_error = "Gmail is not connected"
        state.last_error_ar = _error_ar("Gmail is not connected")
        db.commit()
        return health_payload(db)
    try:
        new_count = 0
        if not state.history_id or int(state.backfill_version or 0) < BACKFILL_VERSION:
            new_count += _backfill(db)
            state.backfill_version = BACKFILL_VERSION
            if not state.history_id:
                state.history_id = current_history_id()
        if state.history_id:
            latest, ids, status = _history_message_ids(state.history_id)
            if status == "expired":
                new_count += _backfill(db)
                state.history_id = current_history_id()
            elif status == "quota":
                raise ValueError("Gmail API quota HTTP 429")
            else:
                for gmail_id in ids:
                    if db.query(InboundMessage).filter_by(gmail_message_id=gmail_id).first():
                        continue
                    try:
                        full = get_monitor_message(gmail_id)
                    except ValueError as exc:
                        if "HTTP 404" in str(exc):
                            continue
                        raise
                    if record_inbound(db, full, notify=notify):
                        new_count += 1
                if latest:
                    state.history_id = latest
        reclassify_pending(db)
        _sync_test_replies(db, notify=notify)
        _retire_unrelated(db)
        state.last_success_at = utcnow()
        state.last_new_count = new_count
        state.failed_attempts = 0
        state.last_error = ""
        state.last_error_ar = ""
        state.backoff_until = None
        state.monitoring_status = "ok"
        state.next_check_at = utcnow() + timedelta(seconds=current_check_seconds())
        db.commit()
        audit(db, "gmail_monitor", "sync_ok", f"new={new_count};history={state.history_id}")
    except Exception as exc:  # noqa: BLE001
        state.monitoring_status = "error"
        state.failed_attempts = (state.failed_attempts or 0) + 1
        state.last_error = str(exc)[:500]
        state.last_error_ar = _error_ar(exc)
        delay = min(900, 30 * (2 ** min(state.failed_attempts, 4)))
        if "429" in str(exc):
            delay = max(delay, 180)
        state.backoff_until = utcnow() + timedelta(seconds=delay)
        state.next_check_at = state.backoff_until
        db.commit()
        audit(db, "gmail_monitor", "sync_failed", state.last_error_ar)
    return health_payload(db)


def monitor_tick(force: bool = False) -> dict:
    global _last_tick
    now = time.time()
    if not force and now - _last_tick < current_check_seconds():
        db = get_session_factory()()
        try:
            return health_payload(db)
        finally:
            db.close()
    if not acquire_monitor_lock():
        db = get_session_factory()()
        try:
            payload = health_payload(db)
            payload["monitoring_status"] = "locked_by_another_process"
            payload["error_ar"] = "نسخة أخرى من المجدول تملك قفل المراقبة. لن تعمل مراقبتان معاً."
            return payload
        finally:
            db.close()
    db = get_session_factory()()
    try:
        result = sync_once(db, force=force, notify=True)
        _last_tick = time.time()
        return result
    finally:
        db.close()


def health_payload(db: Session) -> dict:
    from backend.services.committee_register import register_status
    from backend.services.excel_sync import load_state
    from backend.services.gmail import gmail_connection_status
    from backend.services.conference_paths import register_path

    state = get_state(db)
    today = utcnow().date()
    new_today = 0
    for row in db.query(InboundMessage).all():
        stamp = _aware(row.received_at) or _aware(row.created_at)
        if row.processing_status == "ignored":
            continue
        if stamp and stamp.date() == today:
            new_today += 1
    pending = db.query(InboundMessage).filter(InboundMessage.processing_status.in_(["pending_review", "deferred"])).count()
    ignored_ids = {row.id for row in db.query(InboundMessage).filter_by(processing_status="ignored").all()}
    unread = 0
    for note in db.query(AppNotification).filter_by(unread=True).all():
        if note.inbound_id and note.inbound_id in ignored_ids:
            continue
        unread += 1
    gmail = gmail_connection_status()
    excel = load_state()
    register = register_path()
    scheduler_disabled = os.environ.get("ICFCMA_DISABLE_SCHEDULER") == "1"
    return {
        "gmail_status": gmail.get("status"),
        "gmail_email": gmail.get("email"),
        "gmail_connected": bool(gmail.get("connected") or gmail.get("status") == "connected"),
        "monitoring_status": "disabled" if scheduler_disabled else state.monitoring_status,
        "scheduler": "disabled" if scheduler_disabled else "enabled",
        "history_id": state.history_id,
        "last_success_at": state.last_success_at.isoformat() if state.last_success_at else None,
        "last_attempt_at": state.last_attempt_at.isoformat() if state.last_attempt_at else None,
        "next_check_at": state.next_check_at.isoformat() if state.next_check_at else None,
        "new_messages_today": new_today,
        "pending_decisions": pending,
        "failed_attempts": state.failed_attempts,
        "error_ar": state.last_error_ar,
        "excel_status": "connected" if register else "missing",
        "excel_path": str(register) if register else "",
        "excel_last_success_at": excel.get("last_success_at"),
        "excel_error_ar": excel.get("last_error_ar") or "",
        **{key: value for key, value in register_status().items() if key != "excel_status"},
        "unread_notifications": unread,
        "check_seconds": current_check_seconds(),
        "email_sent": False,
    }


def inbound_dict(row: InboundMessage, include_body: bool = False) -> dict:
    payload = {
        "id": row.id,
        "gmail_message_id": row.gmail_message_id,
        "from_name": row.from_name,
        "from_email": row.from_email,
        "university": row.university,
        "subject": row.subject,
        "received_at": row.received_at.isoformat() if row.received_at else None,
        "classification": row.classification,
        "classification_ar": row.classification_ar,
        "summary_ar": row.summary_ar,
        "proposed_action_ar": row.proposed_action_ar,
        "processing_status": row.processing_status,
        "excel_status": row.excel_status,
        "thank_you_status": row.thank_you_status,
        "member_id": row.member_id,
        "proposed_updates": json.loads(row.proposed_updates_json or "{}"),
        "reply_status": row.reply_status,
        "approval_id": row.approval_id,
        "untrusted": True,
    }
    if include_body:
        payload["body_text"] = row.body_text
        payload["reply_preview"] = row.reply_preview
        payload["snippet"] = row.snippet
    return payload


def notification_dict(row: AppNotification) -> dict:
    return {
        "id": row.id,
        "inbound_id": row.inbound_id,
        "kind": row.kind,
        "title_ar": row.title_ar,
        "body_ar": row.body_ar,
        "lock_screen_ar": row.lock_screen_ar,
        "unread": row.unread,
        "reviewed": row.reviewed,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "open": f"/admin?view=inbox&id={row.inbound_id}" if row.inbound_id else "/admin?view=inbox",
    }


def request_data_approval(db: Session, inbound_id: int, actor: str) -> dict:
    row = db.get(InboundMessage, inbound_id)
    if not row:
        raise ValueError("الرسالة غير موجودة.")
    updates = json.loads(row.proposed_updates_json or "{}")
    if not row.member_id:
        raise ValueError("لا يمكن اعتماد تحديث لأن المرسل غير مطابق لأي أستاذ في السجل.")
    if not updates:
        raise ValueError("لا توجد تحديثات مقترحة يمكن اعتمادها.")
    approval = create_approval(
        db,
        "inbound_update",
        {"inbound_id": row.id, "member_id": row.member_id, "updates": updates, "gmail_message_id": row.gmail_message_id},
        actor,
    )
    row.approval_id = approval.id
    row.processing_status = "awaiting_approval"
    db.commit()
    return {"approval_id": approval.id, "applied": False, "email_sent": False}


def apply_inbound_update(db: Session, payload: dict, actor: str) -> dict:
    row = db.get(InboundMessage, int(payload["inbound_id"]))
    member = db.get(CommitteeMember, int(payload["member_id"]))
    if not row or not member:
        raise ValueError("تعذر تطبيق التحديث لأن الرسالة أو العضو غير موجود.")
    updates = payload.get("updates") or {}
    allowed = {
        "acceptance_status",
        "publication_consent",
        "affiliation_en",
        "affiliation_ar",
        "expertise_en",
        "expertise_ar",
        "reviewer_capacity",
        "participation_role",
        "published",
    }
    for key, value in updates.items():
        if key in allowed and value not in (None, ""):
            setattr(member, key, value)
    if member.publication_consent in {"pending", "denied", "unknown"} and "publication_consent" in updates:
        if updates.get("publication_consent") != "granted":
            member.published = False
    db.commit()
    excel = sync_member_fields(db, member, actor)
    row.excel_status = "updated" if excel.get("ok") and excel.get("updated") else ("verified" if excel.get("ok") else "failed")
    row.processing_status = "applied"
    db.commit()
    website = {
        "prepared": True,
        "public_site_changed": False,
        "note_ar": "أُعدّت معاينة تغيير الموقع. لن يُنشر اسم قبل إذن النشر وموافقة الجامعة.",
    }
    return {
        "member_id": member.id,
        "inbound_id": row.id,
        "excel": excel,
        "website": website,
        "email_sent": False,
    }


def set_processing(db: Session, inbound_id: int, status: str, actor: str) -> dict:
    row = db.get(InboundMessage, inbound_id)
    if not row:
        raise ValueError("الرسالة غير موجودة.")
    if status not in {"deferred", "ignored", "pending_review"}:
        raise ValueError("حالة المعالجة غير مسموحة.")
    row.processing_status = status
    db.commit()
    audit(db, actor, "inbound_status", f"{inbound_id}:{status}")
    return inbound_dict(row, include_body=True)


def request_send_approval(db: Session, inbound_id: int, actor: str) -> dict:
    row = db.get(InboundMessage, inbound_id)
    if not row:
        raise ValueError("الرسالة غير موجودة.")
    if row.reply_status != "draft_ready" or not row.reply_preview:
        raise ValueError("لا يوجد نموذج رسمي معتمد لإعداد الرد. لن يُرسل أي بريد.")
    if not row.from_email:
        raise ValueError("عنوان المرسل غير مؤكد. لن يُرسل أي بريد.")
    approval = create_approval(
        db,
        "email_send",
        {
            "to_address": row.from_email,
            "subject": "Re: " + (row.subject or "ICFCMA 2027"),
            "body": row.reply_preview,
            "send_now": False,
            "kind": "inbound_reply",
            "inbound_id": row.id,
        },
        actor,
    )
    row.approval_id = approval.id
    db.commit()
    return {"approval_id": approval.id, "email_sent": False, "send_now": False}
