from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.services.conference_paths import conference_root
from backend.services.templates import scan_templates

TEST_RECIPIENT = "taefcalls@gmail.com"
TEST_RECIPIENT_NAME = "Test Researcher"
SHEET_NAME = "TEST"
HEADERS = [
    "Recipient",
    "Email",
    "Email type",
    "Sending date and time",
    "Delivery submission status",
    "Gmail Message ID",
    "Thread ID",
    "Reply status",
    "Reply date and time",
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def config_path() -> Path:
    return get_settings().data_dir / "test-mode.json"


def state_path() -> Path:
    return get_settings().data_dir / "test-mode-state.json"


def workbook_path() -> Path:
    folder = get_settings().data_dir / "test-mode"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "ICFCMA-2027-TEST.xlsx"


def test_message_path() -> Path:
    folder = get_settings().data_dir / "test-mode"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "TEST-ONLY-THANK-YOU.txt"


TEST_ONLY_SUBJECT = "[TEST ONLY] ICFCMA 2027 thank-you delivery check"
TEST001_SUBJECT = "[TEST-001] Thank you for joining the ICFCMA 2027 International Scientific Committee"
ORIGINAL_THANK_YOU_RELATIVE = Path("02_اللجان_العلمية") / "رسائل شكر أعضاء اللجنة العلمية - مسودة.docx"
PROFESSOR_MARKERS = (
    "hashema@hu.edu.jo",
    "mhassan@uno.edu",
    "janoliver.schwarz@thi.de",
    "Al-Shurafat",
    "Professor Hassan",
    "Professor Schwarz",
    "forensic accounting",
    "Islamic banking",
    "strategic foresight",
)


def test_only_body() -> str:
    return (
        "This is a TEST ONLY message for ICFCMA 2027 system testing.\n"
        "It is not an official thank-you letter and it is not an approved conference template.\n\n"
        "To: Test Researcher <taefcalls@gmail.com>\n"
        "Conference: From Application to Impact: Managerial and Financial Innovation in the Age of Artificial Intelligence and the Digital Economy\n"
        "Date: Mid-November 2027 (tentative)\n"
        "Location: University of Al-Maarif, Ramadi, Iraq\n\n"
        "Purpose: verify Gmail delivery, the separate test Excel register, and reply monitoring.\n"
        "If this test message arrives, please reply with the word TEST.\n\n"
        "Dr. Baha Aldan Abdulsattar Faraj\n"
        "Organizing committee member\n"
        "College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq\n"
        "Bha.aldan@uoa.edu.iq\n"
    )


def load_test_only_message() -> dict:
    path = test_message_path()
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    subject = TEST_ONLY_SUBJECT
    body = text
    if text.startswith("Subject:"):
        first, _, rest = text.partition("\n")
        subject = first.replace("Subject:", "", 1).strip() or TEST_ONLY_SUBJECT
        body = rest.lstrip("\n")
    return {
        "path": str(path),
        "subject": subject,
        "body": body,
        "official": False,
        "test_only": True,
    }


def place_test_only_message() -> dict:
    path = test_message_path()
    payload = f"Subject: {TEST_ONLY_SUBJECT}\n\n{test_only_body()}"
    path.write_text(payload, encoding="utf-8")
    return load_test_only_message()


def original_thank_you_path() -> Path:
    return conference_root() / ORIGINAL_THANK_YOU_RELATIVE


def test001_message_path() -> Path:
    folder = get_settings().data_dir / "test-mode"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "TEST-001-THANK-YOU.txt"


def _docx_paragraphs(path: Path) -> list[str]:
    from docx import Document

    doc = Document(str(path))
    return [p.text.strip() for p in doc.paragraphs if p.text.strip()]


def _first_original_letter(paragraphs: list[str]) -> list[str]:
    letter = []
    started = False
    for text in paragraphs:
        if text.startswith("To:"):
            if started:
                break
            started = True
            continue
        if started:
            letter.append(text)
    return letter


def build_test001_message() -> dict:
    path = original_thank_you_path()
    if not path.exists():
        return {
            "ok": False,
            "status": "missing_original_template",
            "email_sent": False,
            "template_path": str(path),
            "note_ar": "ملف رسالة الشكر الأصلي غير موجود في مجلد المؤتمر على سطح المكتب.",
        }
    letter = _first_original_letter(_docx_paragraphs(path))
    opening = next((item for item in letter if item.startswith("On behalf of the Organizing Committee")), "")
    recorded = next((item for item in letter if item.startswith("We have recorded your details")), "")
    closing = next((item for item in letter if item.startswith("Thank you again")), "")
    regards = next((item for item in letter if item.startswith("With sincere thanks")), "")
    signature = next((item for item in letter if "Bha.aldan@uoa.edu.iq" in item), "")
    if not all([opening, recorded, closing, regards, signature]):
        return {
            "ok": False,
            "status": "original_template_unreadable",
            "email_sent": False,
            "template_path": str(path),
            "note_ar": "تعذر قراءة رسالة الشكر الأصلية من ملف سطح المكتب.",
        }
    body = "\n\n".join(
        [
            f"Dear {TEST_RECIPIENT_NAME},",
            opening,
            "We greatly appreciate your support.",
            recorded,
            closing,
            regards,
            signature,
        ]
    )
    leaked = [marker for marker in PROFESSOR_MARKERS if marker.lower() in body.lower()]
    if leaked:
        return {
            "ok": False,
            "status": "original_template_contains_other_recipients",
            "email_sent": False,
            "template_path": str(path),
            "note_ar": "رسالة الشكر الأصلية تحتوي بيانات مستلمين آخرين ولن تُرسل.",
        }
    payload = {
        "ok": True,
        "status": "ready_to_send",
        "email_sent": False,
        "official": False,
        "source_status": "draft",
        "recipient": TEST_RECIPIENT,
        "recipient_name": TEST_RECIPIENT_NAME,
        "subject": TEST001_SUBJECT,
        "body": body,
        "template_path": str(path),
        "note_ar": "TEST-001 مبنية من ملف رسالة الشكر الأصلي على سطح المكتب، وموجهة إلى عنوان الاختبار فقط. الملف الأصلي مسودة ويحتوي رسائل مخصصة لأساتذة آخرين، لذلك حُذفت بياناتهم من نسخة الاختبار.",
    }
    test001_message_path().write_text(f"Subject: {TEST001_SUBJECT}\n\n{body}\n", encoding="utf-8")
    return payload


def existing_test001(db: Session | None = None) -> dict:
    state = load_state()
    if (state.get("gmail_message_id") or "").strip() and (state.get("subject") or "") == TEST001_SUBJECT:
        return {
            "found": True,
            "gmail_message_id": state.get("gmail_message_id"),
            "thread_id": state.get("thread_id") or "",
            "status": state.get("delivery_status") or "sent",
            "source": "test_mode_state",
        }
    if db is not None:
        from backend.models import EmailOutbox

        row = (
            db.query(EmailOutbox)
            .filter(
                EmailOutbox.to_address.ilike(TEST_RECIPIENT),
                EmailOutbox.subject == TEST001_SUBJECT,
                EmailOutbox.status.in_(["sent", "sent_unverified", "duplicate_prevented"]),
            )
            .order_by(EmailOutbox.id.desc())
            .first()
        )
        if row:
            return {
                "found": True,
                "gmail_message_id": row.gmail_message_id or "",
                "thread_id": getattr(row, "thread_id", "") or "",
                "status": row.status,
                "outbox_id": row.id,
                "source": "outbox",
            }
    try:
        from backend.services.gmail_oauth import find_sent_message, oauth_connected

        if oauth_connected():
            found = find_sent_message(TEST_RECIPIENT, TEST001_SUBJECT)
            if found:
                return {
                    "found": True,
                    "gmail_message_id": found.get("id") or "",
                    "thread_id": found.get("threadId") or "",
                    "status": "sent",
                    "source": "gmail_sent",
                }
    except Exception:
        pass
    return {"found": False}


def send_test001(db: Session, actor: str = "admin") -> dict:
    if not is_enabled():
        return {"ok": False, "email_sent": False, "status": "test_mode_disabled", "note_ar": "وضع الاختبار غير مفعّل."}
    existing = existing_test001(db)
    if existing.get("found"):
        return {
            "ok": True,
            "email_sent": False,
            "duplicate_prevented": True,
            "status": "duplicate_prevented",
            "recipient": TEST_RECIPIENT,
            "subject": TEST001_SUBJECT,
            "gmail_message_id": existing.get("gmail_message_id") or "",
            "thread_id": existing.get("thread_id") or "",
            "note_ar": "TEST-001 موجود مسبقاً. لم تُرسل رسالة ثانية.",
            "workbook_rows": read_workbook_rows(),
        }
    built = build_test001_message()
    if not built.get("ok"):
        return built
    from backend.services.gmail import queue_email, send_outbox_item

    item = queue_email(db, TEST_RECIPIENT, built["subject"], built["body"])
    item = send_outbox_item(db, item)
    sent = item.status == "sent" and bool(item.gmail_message_id)
    if sent or item.status == "duplicate_prevented":
        save_state(
            {
                "gmail_message_id": item.gmail_message_id or "",
                "thread_id": getattr(item, "thread_id", "") or "",
                "subject": TEST001_SUBJECT,
                "sent_at": item.sent_at.isoformat() if item.sent_at else utcnow().isoformat(),
                "delivery_status": item.status,
                "reply_status": "Awaiting Reply",
            }
        )
    audit(db, actor, "test001_send", f"{item.status}:{item.gmail_message_id or ''}")
    return {
        "ok": sent or item.status == "duplicate_prevented",
        "email_sent": sent,
        "duplicate_prevented": item.status == "duplicate_prevented",
        "status": item.status,
        "error": item.error or "",
        "recipient": TEST_RECIPIENT,
        "subject": TEST001_SUBJECT,
        "body": built["body"],
        "template_path": built["template_path"],
        "gmail_message_id": item.gmail_message_id or "",
        "thread_id": getattr(item, "thread_id", "") or "",
        "outbox_id": item.id,
        "workbook_rows": read_workbook_rows(),
        "note_ar": (
            "أُرسلت TEST-001 عبر Gmail."
            if sent
            else "لم يُؤكد إرسال TEST-001 بمعرّف Gmail."
        ),
    }


def _read_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return dict(default)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(default)
    return payload if isinstance(payload, dict) else dict(default)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def default_config() -> dict:
    return {
        "enabled": False,
        "recipient": TEST_RECIPIENT,
        "recipient_name": TEST_RECIPIENT_NAME,
        "check_seconds": 60,
        "updated_at": None,
    }


def load_config() -> dict:
    payload = default_config()
    payload.update(_read_json(config_path(), default_config()))
    payload["recipient"] = TEST_RECIPIENT
    payload["recipient_name"] = TEST_RECIPIENT_NAME
    payload["enabled"] = bool(payload.get("enabled"))
    payload["check_seconds"] = 60 if payload["enabled"] else 120
    return payload


def save_config(enabled: bool, actor: str = "system") -> dict:
    payload = load_config()
    payload["enabled"] = bool(enabled)
    payload["check_seconds"] = 60 if payload["enabled"] else 120
    payload["updated_at"] = utcnow().isoformat()
    payload["updated_by"] = actor
    _write_json(config_path(), payload)
    if payload["enabled"]:
        ensure_workbook()
    return load_config()


def is_enabled() -> bool:
    return bool(load_config().get("enabled"))


def check_seconds() -> int:
    return 60 if is_enabled() else 120


def load_state() -> dict:
    return _read_json(
        state_path(),
        {
            "gmail_message_id": "",
            "thread_id": "",
            "subject": "",
            "sent_at": "",
            "delivery_status": "",
            "reply_status": "",
            "reply_gmail_id": "",
            "reply_at": "",
        },
    )


def save_state(payload: dict) -> dict:
    current = load_state()
    current.update(payload)
    _write_json(state_path(), current)
    return current


def admin_status() -> dict:
    config = load_config()
    state = load_state()
    preview = prepare_thank_you_preview()
    return {
        **config,
        "state": state,
        "workbook": str(workbook_path()) if workbook_path().exists() else "",
        "preview": preview,
        "test001": build_test001_message(),
        "test001_existing": existing_test001(),
        "email_sent": bool((state.get("gmail_message_id") or "").strip()),
        "production_excel_untouched": True,
    }


def ensure_workbook() -> Path:
    path = workbook_path()
    if path.exists():
        return path
    wb = Workbook()
    sheet = wb.active
    sheet.title = SHEET_NAME
    sheet.append(HEADERS)
    wb.save(path)
    wb.close()
    return path


def _header_map(sheet) -> dict[str, int]:
    mapping = {}
    for index, cell in enumerate(sheet[1], start=1):
        mapping[str(cell.value or "").strip()] = index
    return mapping


def record_test_send(
    *,
    recipient: str,
    email_type: str,
    sent_at: str,
    delivery_status: str,
    gmail_message_id: str,
    thread_id: str,
    reply_status: str = "Awaiting Reply",
) -> dict:
    if recipient.strip().lower() != TEST_RECIPIENT:
        raise ValueError("وضع الاختبار يقبل عنوان الاختبار فقط.")
    path = ensure_workbook()
    wb = load_workbook(path)
    sheet = wb[SHEET_NAME]
    headers = _header_map(sheet)
    target = None
    for row in range(2, sheet.max_row + 1):
        existing_id = str(sheet.cell(row, headers["Gmail Message ID"]).value or "")
        existing_email = str(sheet.cell(row, headers["Email"]).value or "").strip().lower()
        if gmail_message_id and existing_id == gmail_message_id:
            target = row
            break
        if existing_email == TEST_RECIPIENT and not existing_id:
            target = row
            break
    if target is None:
        target = sheet.max_row + 1
    values = {
        "Recipient": TEST_RECIPIENT_NAME,
        "Email": TEST_RECIPIENT,
        "Email type": email_type,
        "Sending date and time": sent_at,
        "Delivery submission status": delivery_status,
        "Gmail Message ID": gmail_message_id,
        "Thread ID": thread_id,
        "Reply status": reply_status,
        "Reply date and time": "",
    }
    for key, value in values.items():
        sheet.cell(target, headers[key]).value = value
    wb.save(path)
    wb.close()
    save_state(
        {
            "gmail_message_id": gmail_message_id,
            "thread_id": thread_id,
            "sent_at": sent_at,
            "delivery_status": delivery_status,
            "reply_status": reply_status,
        }
    )
    verified = read_workbook_rows()
    return {"ok": True, "path": str(path), "row": target, "rows": verified, "email_resent": False}


def record_test_reply(*, gmail_message_id: str, replied_at: str) -> dict:
    path = ensure_workbook()
    wb = load_workbook(path)
    sheet = wb[SHEET_NAME]
    headers = _header_map(sheet)
    updated = 0
    for row in range(2, sheet.max_row + 1):
        email = str(sheet.cell(row, headers["Email"]).value or "").strip().lower()
        if email != TEST_RECIPIENT:
            continue
        current = str(sheet.cell(row, headers["Reply status"]).value or "")
        if current == "Replied":
            continue
        sheet.cell(row, headers["Reply status"]).value = "Replied"
        sheet.cell(row, headers["Reply date and time"]).value = replied_at
        updated += 1
    wb.save(path)
    wb.close()
    save_state({"reply_status": "Replied", "reply_gmail_id": gmail_message_id, "reply_at": replied_at})
    return {"ok": True, "updated": updated, "rows": read_workbook_rows(), "email_resent": False}


def read_workbook_rows() -> list[dict]:
    path = workbook_path()
    if not path.exists():
        return []
    wb = load_workbook(path, data_only=True)
    sheet = wb[SHEET_NAME]
    headers = [str(cell.value or "") for cell in sheet[1]]
    rows = []
    for raw in sheet.iter_rows(min_row=2, values_only=True):
        if not any(raw):
            continue
        rows.append({headers[index]: raw[index] for index in range(len(headers))})
    wb.close()
    return rows


def enforce_recipient(to_address: str, cc: str = "", bcc: str = "") -> None:
    if not is_enabled():
        return
    extras = [item.strip() for item in (cc or "").replace(";", ",").split(",") if item.strip()]
    extras += [item.strip() for item in (bcc or "").replace(";", ",").split(",") if item.strip()]
    if extras:
        raise ValueError("وضع الاختبار يمنع النسخة CC والنسخة المخفية BCC.")
    addresses = [item.strip().lower() for item in (to_address or "").replace(";", ",").split(",") if item.strip()]
    if addresses != [TEST_RECIPIENT]:
        raise ValueError("وضع الاختبار يسمح بالإرسال إلى عنوان الاختبار فقط.")


def thank_you_category() -> dict:
    catalog = scan_templates()
    return next((item for item in catalog.get("categories") or [] if item.get("code") == "04"), {})


def prepare_thank_you_preview() -> dict:
    category = thank_you_category()
    templates = category.get("templates") or []
    approved = [item for item in templates if item.get("approval_status") == "approved" and item.get("official")]
    draft = templates[0] if templates else {}
    official_ok = category.get("status") == "approved" and bool(approved)
    test_message = load_test_only_message()
    preview = {
        "status": "ready_for_approval" if official_ok else "missing_official_template",
        "blocked": not official_ok,
        "email_sent": False,
        "awaiting_administrator_approval": official_ok,
        "recipient": TEST_RECIPIENT,
        "recipient_name": TEST_RECIPIENT_NAME,
        "subject": "[TEST-001] Thank you for joining the ICFCMA 2027 scientific committee" if official_ok else "",
        "body": "",
        "template_path": (approved[0].get("source_file") if approved else draft.get("source_file") or ""),
        "template_status": category.get("status") or "missing",
        "official": official_ok,
        "test_only": False,
        "test_message": test_message,
        "note_ar": (
            "المعاينة جاهزة وبانتظار موافقة المسؤول. لن يُرسل أي بريد قبل الموافقة."
            if official_ok
            else "لا يوجد نموذج شكر إنجليزي رسمي معتمد. المسودة الموجودة لا تُستخدم كنموذج رسمي، ولن يُختلق نص رسمي بديل."
        ),
    }
    if official_ok:
        body = approved[0].get("preview") or ""
        preview["body"] = body.replace("{{full_name_en}}", TEST_RECIPIENT_NAME)
    if test_message:
        preview["test_only_ready"] = True
        preview["test_note_ar"] = (
            "وُضعت رسالة اختبارية فقط للتجربة. ليست نموذجاً رسمياً، ولن تُرسل قبل موافقة المسؤول."
        )
    else:
        preview["test_only_ready"] = False
        preview["test_note_ar"] = "لم تُوضع رسالة اختبارية بعد."
    return preview


def prepare_test_only_preview() -> dict:
    placed = place_test_only_message()
    preview = prepare_thank_you_preview()
    return {
        **preview,
        "status": "test_only_ready",
        "blocked": True,
        "email_sent": False,
        "approval_created": False,
        "awaiting_administrator_approval": True,
        "official": False,
        "test_only": True,
        "recipient": TEST_RECIPIENT,
        "recipient_name": TEST_RECIPIENT_NAME,
        "subject": placed.get("subject") or TEST_ONLY_SUBJECT,
        "body": placed.get("body") or test_only_body(),
        "template_path": placed.get("path") or str(test_message_path()),
        "template_status": "test_only",
        "note_ar": "وُضعت رسالة اختبارية فقط للتجربة. ليست نموذجاً رسمياً معتمداً، ولن يُرسل أي بريد قبل موافقة المسؤول.",
        "test_only_ready": True,
        "test_message": placed,
    }


def guard_outgoing(db: Session | None, to_address: str, cc: str = "", bcc: str = "", actor: str = "system") -> None:
    try:
        enforce_recipient(to_address, cc=cc, bcc=bcc)
    except ValueError as exc:
        if db is not None:
            audit(db, actor, "test_mode_blocked", f"{to_address}:{exc}")
        raise


def note_send_result(db: Session, *, to_address: str, subject: str, status: str, gmail_message_id: str, thread_id: str = "") -> None:
    if not is_enabled():
        return
    if (to_address or "").strip().lower() != TEST_RECIPIENT:
        return
    if status not in {"sent", "duplicate_prevented"}:
        return
    record_test_send(
        recipient=TEST_RECIPIENT,
        email_type="TEST-001" if "TEST-001" in (subject or "") else "thank_you_test",
        sent_at=utcnow().isoformat(),
        delivery_status=status,
        gmail_message_id=gmail_message_id or "",
        thread_id=thread_id or "",
        reply_status="Awaiting Reply",
    )
    audit(db, "test_mode", "test_excel_updated", f"{gmail_message_id}:{status}")
