from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.models import CommitteeMember
from backend.services.conference_paths import register_path

THANK_YOU_HEADER = "رسالة الشكر"
EMAIL_HEADER = "البريد الإلكتروني"
ORCID_HEADER = "ORCID"
SHEET_NAME = "الموافقون"
HEADER_ROW = 4


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def queue_path() -> Path:
    return get_settings().data_dir / "sync_queue.json"


def state_path() -> Path:
    return get_settings().data_dir / "sync_state.json"


def load_queue() -> list[dict]:
    path = queue_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_queue(rows: list[dict]) -> None:
    queue_path().write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def load_state() -> dict:
    path = state_path()
    if not path.exists():
        return {"last_success_at": None, "last_error_ar": "", "history": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    state_path().write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def enqueue(job: dict) -> dict:
    rows = load_queue()
    job = {**job, "queued_at": utcnow().isoformat(), "status": "queued"}
    rows.append(job)
    save_queue(rows)
    state = load_state()
    state["last_error_ar"] = job.get("error_ar") or state.get("last_error_ar") or ""
    save_state(state)
    return job


def _backup_workbook(path: Path) -> Path:
    backup_dir = get_settings().backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    target = backup_dir / f"register-{stamp}.xlsx"
    shutil.copy2(path, target)
    load_workbook(target).close()
    return target


def _headers(sheet) -> dict[str, int]:
    mapping = {}
    for cell in sheet[HEADER_ROW]:
        if cell.value:
            mapping[str(cell.value).strip()] = cell.column
    return mapping


def find_register_row(email: str = "", orcid: str = "") -> dict:
    path = register_path()
    if not path:
        return {"found": False, "error_ar": "سجل الموافقين غير موجود في المسار المعتمد."}
    wb = load_workbook(path, data_only=True)
    if SHEET_NAME not in wb.sheetnames:
        wb.close()
        return {"found": False, "error_ar": "ورقة الموافقون غير موجودة."}
    sheet = wb[SHEET_NAME]
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER)
    orcid_col = headers.get(ORCID_HEADER)
    thank_col = headers.get(THANK_YOU_HEADER)
    match = None
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        row_email = str(sheet.cell(row, email_col).value or "").strip().lower() if email_col else ""
        row_orcid = str(sheet.cell(row, orcid_col).value or "").strip() if orcid_col else ""
        if email and row_email == email.lower():
            match = row
            break
        if orcid and row_orcid == orcid:
            match = row
            break
    result = {
        "found": bool(match),
        "path": str(path),
        "sheet": SHEET_NAME,
        "row": match,
        "email": sheet.cell(match, email_col).value if match and email_col else None,
        "orcid": sheet.cell(match, orcid_col).value if match and orcid_col else None,
        "thank_you": sheet.cell(match, thank_col).value if match and thank_col else None,
        "mtime": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
    }
    wb.close()
    return result


def sync_thank_you(
    db: Session,
    email: str,
    orcid: str = "",
    actor: str = "system",
    mode: str = "automatic_after_send",
) -> dict:
    path = register_path()
    if not path:
        error = {
            "ok": False,
            "mode": mode,
            "error_ar": "تعذرت مزامنة Excel لأن سجل الموافقين غير موجود.",
            "email_resent": False,
        }
        enqueue({"kind": "thank_you", "email": email, "orcid": orcid, **error})
        return error
    try:
        backup = _backup_workbook(path)
        wb = load_workbook(path)
        sheet = wb[SHEET_NAME]
        headers = _headers(sheet)
        email_col = headers.get(EMAIL_HEADER)
        orcid_col = headers.get(ORCID_HEADER)
        thank_col = headers.get(THANK_YOU_HEADER)
        if not email_col or not thank_col:
            raise ValueError("أعمدة البريد أو رسالة الشكر غير موجودة في السجل.")
        target_row = None
        for row in range(HEADER_ROW + 1, sheet.max_row + 1):
            row_email = str(sheet.cell(row, email_col).value or "").strip().lower()
            row_orcid = str(sheet.cell(row, orcid_col).value or "").strip() if orcid_col else ""
            if email and row_email == email.lower():
                if orcid and row_orcid and row_orcid != orcid:
                    wb.close()
                    error = {
                        "ok": False,
                        "mode": mode,
                        "error_ar": "تعارض بين البريد وORCID في سجل Excel. لم يُحدَّث الصف.",
                        "email_resent": False,
                    }
                    enqueue({"kind": "thank_you", "email": email, **error})
                    return error
                target_row = row
                break
        if not target_row:
            wb.close()
            error = {
                "ok": False,
                "mode": mode,
                "error_ar": "لم يُعثر على الأستاذ في سجل Excel بالبريد أو ORCID.",
                "email_resent": False,
            }
            enqueue({"kind": "thank_you", "email": email, **error})
            return error
        previous = sheet.cell(target_row, thank_col).value
        already = str(previous or "").strip() in {"أُرسلت", "أرسلت", "sent"}
        if not already:
            sheet.cell(target_row, thank_col).value = "أُرسلت"
            wb.save(path)
        wb.close()
        member = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(email)).first()
        if member:
            member.thank_you_status = "sent"
            db.commit()
        result = {
            "ok": True,
            "mode": mode,
            "path": str(path),
            "sheet": SHEET_NAME,
            "row": target_row,
            "previous": previous,
            "updated": not already,
            "already_marked": already,
            "backup": str(backup),
            "email_resent": False,
            "note_ar": (
                "القيمة كانت مسجّلة مسبقاً في Excel. لم تُعتبر هذه مزامنة تلقائية وقت الإرسال."
                if already
                else "تم تحديث خلية رسالة الشكر بعد التحقق."
            ),
        }
        state = load_state()
        state["last_success_at"] = utcnow().isoformat()
        state["last_error_ar"] = ""
        history = state.get("history") or []
        history.append(result)
        state["history"] = history[-50:]
        save_state(state)
        audit(db, actor, "excel_sync", f"{mode}:{email}:row{target_row}:updated={not already}")
        return result
    except PermissionError:
        error = {
            "ok": False,
            "mode": mode,
            "error_ar": "ملف Excel مقفل أو مفتوح لدى مستخدم آخر. حُفظ الإرسال ولم تُعد الرسالة.",
            "email_resent": False,
        }
        enqueue({"kind": "thank_you", "email": email, "orcid": orcid, **error})
        audit(db, actor, "excel_sync_failed", error["error_ar"])
        return error
    except Exception as exc:  # noqa: BLE001
        error = {
            "ok": False,
            "mode": mode,
            "error_ar": f"فشلت مزامنة Excel: {exc}",
            "email_resent": False,
        }
        enqueue({"kind": "thank_you", "email": email, "orcid": orcid, **error})
        audit(db, actor, "excel_sync_failed", str(exc)[:300])
        return error


def sync_member_fields(db: Session, member: CommitteeMember, actor: str = "system") -> dict:
    path = register_path()
    if not path:
        return {"ok": False, "updated": False, "error_ar": "سجل الموافقين غير موجود.", "email_resent": False}
    field_headers = {
        "affiliation_ar": "الجامعة أو الجهة",
        "affiliation_en": "الجامعة أو الجهة",
        "expertise_ar": "التخصص",
        "expertise_en": "التخصص",
        "reviewer_capacity": "الحد الأقصى للبحوث",
        "publication_consent": "إذن نشر الاسم",
        "orcid": "ORCID",
    }
    try:
        backup = _backup_workbook(path)
        wb = load_workbook(path)
        sheet = wb[SHEET_NAME]
        headers = _headers(sheet)
        email_col = headers.get(EMAIL_HEADER)
        orcid_col = headers.get(ORCID_HEADER)
        target_row = None
        for row in range(HEADER_ROW + 1, sheet.max_row + 1):
            row_email = str(sheet.cell(row, email_col).value or "").strip().lower() if email_col else ""
            row_orcid = str(sheet.cell(row, orcid_col).value or "").strip() if orcid_col else ""
            if member.email and row_email == member.email.lower():
                target_row = row
                break
            if member.orcid and row_orcid == member.orcid:
                target_row = row
                break
        if not target_row:
            wb.close()
            return {"ok": False, "updated": False, "error_ar": "لم يُعثر على الأستاذ في سجل Excel.", "email_resent": False}
        changed = {}
        consent_map = {"granted": "نعم", "denied": "لا", "pending": "بانتظار", "unknown": ""}
        for field, header in field_headers.items():
            col = headers.get(header)
            value = getattr(member, field, None)
            if not col or value in (None, ""):
                continue
            if field == "publication_consent":
                value = consent_map.get(str(value), str(value))
            previous = sheet.cell(target_row, col).value
            if str(previous or "") != str(value):
                sheet.cell(target_row, col).value = value
                changed[header] = {"previous": previous, "saved": value}
        if changed:
            wb.save(path)
        wb.close()
        verified = {}
        check = load_workbook(path, data_only=True)
        check_sheet = check[SHEET_NAME]
        check_headers = _headers(check_sheet)
        for header, pair in changed.items():
            col = check_headers.get(header)
            verified[header] = check_sheet.cell(target_row, col).value if col else None
        check.close()
        mismatches = [header for header, pair in changed.items() if str(verified.get(header) or "") != str(pair["saved"])]
        result = {
            "ok": not mismatches,
            "updated": bool(changed) and not mismatches,
            "row": target_row,
            "changed": changed,
            "verified": verified,
            "backup": str(backup),
            "email_resent": False,
            "error_ar": "تعذر التحقق من قيم Excel بعد الحفظ." if mismatches else "",
        }
        state = load_state()
        if result["ok"]:
            state["last_success_at"] = utcnow().isoformat()
            state["last_error_ar"] = ""
        else:
            state["last_error_ar"] = result["error_ar"]
        save_state(state)
        audit(db, actor, "excel_member_sync", f"{member.email}:updated={result['updated']}")
        return result
    except PermissionError:
        return {"ok": False, "updated": False, "error_ar": "ملف Excel مقفل أو مفتوح لدى مستخدم آخر.", "email_resent": False}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "updated": False, "error_ar": f"فشلت مزامنة Excel: {exc}", "email_resent": False}


def retry_queue(db: Session, actor: str = "system") -> dict:
    remaining = []
    results = []
    for job in load_queue():
        if job.get("kind") != "thank_you":
            remaining.append(job)
            continue
        result = sync_thank_you(db, job.get("email") or "", job.get("orcid") or "", actor, mode="queued_retry")
        results.append(result)
        if not result.get("ok"):
            remaining.append(job)
    save_queue(remaining)
    return {"retried": len(results), "remaining": len(remaining), "results": results, "email_resent": False}
