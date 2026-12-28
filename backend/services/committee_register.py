from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.models import CommitteeMember, InboundMessage
from backend.services.conference_paths import conference_root, register_path
from backend.services.excel_sync import EMAIL_HEADER, HEADER_ROW, SHEET_NAME, _backup_workbook, _headers

BAGHDAD = timezone(timedelta(hours=3))
REGISTER_NAME = "سجل الموافقين - اللجنة العلمية ICFCMA 2027.xlsx"
INVITATION_FILE = "دعوات اللجنة العلمية - 26-12-2026.md"
DECLINED_SHEET = "اعتذارات"
REVIEW_SHEET = "تحكيم فقط"
OTHER_SHEET = "ردود أخرى"
TRACK_AR = {
    "management": "العلوم الإدارية",
    "economics": "الاقتصاد والمالية",
    "accounting": "العلوم المحاسبية",
    "interdisciplinary": "المحور التكاملي",
    "technical": "المسار التقني",
}
CONSENT_AR = {
    "granted_written": "وافق خطياً",
    "granted_organizer": "بتأكيد المنظم",
    "pending": "بانتظار رده",
    "denied": "رفض",
    "unknown": "",
}
THANK_AR = {
    "sent": "أُرسلت",
    "not_sent": "لم تُرسل",
    "draft": "مسودة",
    "not_applicable": "لا ينطبق",
}
KIND_AR = {
    "declined": "اعتذار عن عضوية اللجنة",
    "review_only": "تحكيم فقط دون عضوية",
    "other": "رد آخر على الدعوة",
    "accepted": "قبول عضوية اللجنة",
}
EMAIL_ALIASES = {
    "profdrmasumbillah@yahoo.com": "mbmohamad@kau.edu.sa",
}
INVITE_TRACK_RE = re.compile(r"Track\s+(IV|V|I{1,3})\s+-\s+([^\n.]+)", re.I)
EMAIL_RE = re.compile(r"\*\*To:\*\*\s*([^\s]+)", re.I)
ORCID_RE = re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b")
RANK_RE = re.compile(
    r"((?:Senior |Associate |Assistant )?Professor(?: of [^\n,]{0,60})?|Prof\.?\s*Dr\.?[^\n,]{0,40}|Dr\.\s*[^\n,]{0,40})",
    re.I,
)
AFFIL_RE = re.compile(r"^.*\b(University|College|Institute|School of)\b.*$", re.I | re.M)
COUNTRY_HINTS = (
    ("pakistan", "باكستان"),
    ("oman", "عُمان"),
    ("turkey", "تركيا"),
    ("türkiye", "تركيا"),
    ("iraq", "العراق"),
    ("saudi", "السعودية"),
    ("qatar", "قطر"),
    ("emirates", "الإمارات"),
    ("uae", "الإمارات"),
    ("jordan", "الأردن"),
    ("malaysia", "ماليزيا"),
    ("egypt", "مصر"),
    ("cairo", "مصر"),
)
TRACK_FROM_INVITE = {
    "i": "management",
    "ii": "economics",
    "iii": "accounting",
    "iv": "interdisciplinary",
    "v": "technical",
}
COMMITTEE_SUBJECT_MARKERS = (
    "scientific committee",
    "اللجنة العلمية",
    "invitation: icfcma 2027 conference",
    "شكر وتقدير على عضوية اللجنة العلمية",
)
EXCLUDE_SUBJECT_MARKERS = (
    "guest editor",
    "special issue",
    "تحرير مجلد",
)
QUOTE_HEADER_RE = re.compile(
    r"^(on .+ wrote:|from:\s|sent:\s|.+ yazmış:|في .+ كتب:|-+ ?forwarded message|-+ ?original message|_{5,})",
    re.I,
)
HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(name="Arial", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Arial", size=15, bold=True)
BODY_FONT = Font(name="Arial", size=10)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
RIGHT = Alignment(horizontal="right", vertical="center", wrap_text=True)
ACCEPTED_WIDTHS = [6, 28, 34, 36, 42, 16, 36, 22, 36, 14, 16, 16, 14, 22, 42, 14, 14, 14, 16, 16]


def baghdad_now() -> datetime:
    return datetime.now(BAGHDAD)


def canonical_email(email: str) -> str:
    value = (email or "").strip().lower()
    return EMAIL_ALIASES.get(value, value)


def register_file() -> Path:
    existing = register_path()
    if existing:
        return existing
    folder = conference_root() / "02_اللجان_العلمية"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / REGISTER_NAME


def invitation_tracks() -> dict[str, str]:
    path = conference_root() / "02_اللجان_العلمية" / INVITATION_FILE
    mapping: dict[str, str] = {
        "ergundogan@cankaya.edu.tr": "economics",
        "myazici@cankaya.edu.tr": "economics",
    }
    if not path.exists():
        return mapping
    text = path.read_text(encoding="utf-8")
    current_email = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            if stripped.startswith("###"):
                current_email = ""
            continue
        email_match = EMAIL_RE.search(line)
        if email_match:
            current_email = email_match.group(1).strip().lower()
            if "@" not in current_email:
                current_email = ""
            continue
        track_match = INVITE_TRACK_RE.search(line)
        if track_match and current_email and current_email not in mapping:
            mapping[current_email] = TRACK_FROM_INVITE.get(track_match.group(1).lower(), "")
    return mapping


def html_to_text(value: str) -> str:
    text = html.unescape(value or "")
    if "<" in text and ">" in text:
        text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>", "\n", text)
        text = re.sub(r"(?i)</(p|div|tr|li|h[1-6]|blockquote)>", "\n", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html.unescape(text)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return text.strip()


def _is_quote_header(line: str) -> bool:
    return bool(QUOTE_HEADER_RE.search((line or "").strip()))


def plain_reply(value: str) -> str:
    lines = html_to_text(value).splitlines()
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index < len(lines) and (_is_quote_header(lines[index]) or lines[index].lstrip().startswith(">")):
        while index < len(lines):
            stripped = lines[index].strip()
            if (
                not stripped
                or stripped.startswith(">")
                or _is_quote_header(lines[index])
                or "disclaimer" in stripped.lower()
                or stripped.startswith("YASAL")
                or stripped.startswith("Links:")
                or stripped.startswith("[1]")
            ):
                index += 1
                continue
            break
        lines = lines[index:]
    kept: list[str] = []
    for line in lines:
        if _is_quote_header(line) or line.lstrip().startswith(">"):
            break
        if line.strip().lower().startswith("-----") and "forwarded" in line.lower():
            break
        kept.append(line)
    return "\n".join(kept).strip()


def _invite_related(row: InboundMessage) -> bool:
    subject = html.unescape(row.subject or "").lower()
    if any(token in subject for token in EXCLUDE_SUBJECT_MARKERS) and "scientific committee" not in subject:
        return False
    blob = f"{subject} {html.unescape(row.snippet or '')}".lower()
    return any(token in subject or token in blob for token in COMMITTEE_SUBJECT_MARKERS)


def _collapsed(text: str) -> str:
    normalized = (text or "").replace("’", "'").replace("‘", "'").replace("`", "'")
    return re.sub(r"\s+", " ", normalized).strip().lower()


def classify_other_reply(row: InboundMessage) -> str:
    raw = row.body_text or row.snippet or ""
    reply = plain_reply(raw)
    text = _collapsed(reply)
    arabic = reply
    if any(
        token in text
        for token in (
            "unable to accept",
            "will not be able to join",
            "won't be able to do that",
            "will not be able to",
            "won't be able to",
            "decline both",
            "respectfully decline",
            "i must decline",
            "do not foresee",
            "outside my areas of expertise",
            "cannot make any contribution",
            "cannot help with your conference",
            "i cannot help",
        )
    ) or any(token in arabic for token in ("أعتذر", "اعتذر", "لن أتمكن")):
        return "declined"
    subject = (row.subject or "").lower()
    automatic = any(token in subject for token in ("automatic reply", "auto reply", "away from my desk", "out of office"))
    if automatic:
        return "other"
    if row.classification == "declined_invitation" and "guest editor" not in subject:
        return "declined"
    if row.classification == "committee_acceptance" or any(
        token in text
        for token in (
            "i accept",
            "yes, i accept",
            "pleased to accept",
            "happy to support",
            "accept your invitation",
            "accept the invitation",
            "honored to accept",
            "honoured to accept",
            "accept membership",
            "join the scientific committee",
            "join the international scientific committee",
            "list me as a member",
            "أوافق",
            "اوافق",
        )
    ):
        return "accepted"
    if ("review" in text or "تحكيم" in arabic) and any(
        re.search(rf"\b{re.escape(token)}\b", text)
        for token in (
            "happy to review",
            "glad to review",
            "able to review",
            "review two",
            "review the conference papers",
        )
    ):
        return "review_only"
    if any(
        token in text or token in subject
        for token in (
            "away",
            "out of office",
            "out of the office",
            "holidays",
            "winter break",
            "limited access",
            "automatic reply",
            "auto reply",
            "on leave",
            "study leave",
        )
    ):
        return "other"
    if row.classification == "committee_acceptance":
        return "accepted"
    return ""


def _style_header(sheet, headers: list[str], title: str, note: str, widths: list[int] | None = None) -> None:
    sheet.sheet_view.rightToLeft = True
    sheet["A1"] = title
    sheet["A1"].font = TITLE_FONT
    sheet["A1"].alignment = RIGHT
    sheet["A2"] = note
    sheet["A2"].font = BODY_FONT
    sheet["A2"].alignment = RIGHT
    for index, header in enumerate(headers, start=1):
        cell = sheet.cell(HEADER_ROW, index, header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = CENTER
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A{HEADER_ROW}:{get_column_letter(len(headers))}{HEADER_ROW}"
    used = widths or [6, 28, 34, 28, 36, 16, 22, 20, 42, 18, 22, 42]
    for index, width in enumerate(used[: len(headers)], start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def _write_rows(sheet, rows: list[list]) -> None:
    for row_index, values in enumerate(rows, start=HEADER_ROW + 1):
        for col, value in enumerate(values, start=1):
            cell = sheet.cell(row_index, col, value)
            cell.font = BODY_FONT
            cell.alignment = CENTER


def _ensure_sheet(wb, name: str):
    if name in wb.sheetnames:
        del wb[name]
    return wb.create_sheet(name)


def _accepted_emails(sheet) -> set[str]:
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER)
    found = set()
    if not email_col:
        return found
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        email = canonical_email(str(sheet.cell(row, email_col).value or ""))
        if email:
            found.add(email)
    return found


def _number_formula(row: int) -> str:
    return f'=IF(C{row}="","",COUNTA(C$5:C{row}))'


def _ensure_number_formulas(sheet) -> None:
    last = max(sheet.max_row, HEADER_ROW + 1)
    for row in range(HEADER_ROW + 1, last + 1):
        sheet.cell(row, 1, _number_formula(row))
        sheet.cell(row, 1).font = BODY_FONT
        sheet.cell(row, 1).alignment = CENTER


def _arabic_note(member: CommitteeMember) -> str:
    notes = []
    source = member.source_notes or ""
    notes.append("قبول بالبريد.")
    if "yahoo.com" in source.lower() or "alternative" in source.lower() or "بديل" in source:
        notes.append("طُلب التواصل عبر البريد البديل الوارد في الرسالة.")
    if member.publication_consent == "pending":
        notes.append("إذن نشر الاسم غير مؤكد بعد.")
    elif member.publication_consent == "granted_written":
        notes.append("إذن نشر الاسم مؤكد خطياً.")
    if member.thank_you_status == "not_sent":
        notes.append("رسالة الشكر لم تُرسل.")
    if not (member.name_ar or "").strip():
        notes.append("الاسم العربي غير وارد في الرد.")
    if not (member.academic_rank or "").strip():
        notes.append("اللقب العلمي غير وارد في الرد.")
    if member.reviewer_capacity is None:
        notes.append("عدد البحوث غير محدد في الرد.")
    return " ".join(notes)


def _member_row(member: CommitteeMember, number, received: datetime | None) -> list:
    country = member.country_ar or member.country_en
    affiliation = member.affiliation_ar or member.affiliation_en
    expertise = member.expertise_ar or member.expertise_en
    consent = CONSENT_AR.get(member.publication_consent or "", member.publication_consent or "")
    thank = THANK_AR.get(member.thank_you_status or "", member.thank_you_status or "")
    needed = member.source_notes or ""
    if needed.lower().startswith("email") or "track " in needed.lower():
        needed = _arabic_note(member)
    elif member.publication_consent == "pending" and "إذن" not in needed:
        needed = (needed + " | تأكيد إذن نشر الاسم").strip(" |")
    return [
        number,
        member.name_ar or "",
        member.name_en or "",
        member.academic_rank or "",
        affiliation,
        country,
        member.email or "",
        TRACK_AR.get(member.track or "", member.track or ""),
        expertise,
        member.reviewer_capacity,
        received.date() if received else None,
        consent,
        thank,
        member.orcid or "",
        needed,
        member.scopus_documents,
        member.h_index,
        member.citations,
        member.openalex_works,
        member.metrics_checked_on or None,
    ]


def _row_email(sheet, row: int, email_col: int) -> str:
    return canonical_email(str(sheet.cell(row, email_col).value or ""))


def _first_empty_accepted_row(sheet, email_col: int) -> int:
    row = HEADER_ROW + 1
    while True:
        email = str(sheet.cell(row, email_col).value or "").strip()
        name = str(sheet.cell(row, 3).value or "").strip()
        if not email and not name:
            return row
        row += 1
        if row > 400:
            return row


def _write_accepted_row(sheet, row: int, values: list) -> None:
    for col, value in enumerate(values, start=1):
        cell = sheet.cell(row, col, value if col != 1 else _number_formula(row))
        cell.font = BODY_FONT
        cell.alignment = CENTER


def _refresh_generated_accepted_rows(sheet, members: list[CommitteeMember], received_by_email: dict[str, datetime]) -> None:
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER, 7)
    by_email = {canonical_email(member.email or ""): member for member in members}
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        email = _row_email(sheet, row, email_col)
        member = by_email.get(email)
        if not member:
            continue
        values = _member_row(member, _number_formula(row), received_by_email.get(email))
        _write_accepted_row(sheet, row, values)


def _compact_accepted(sheet) -> None:
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER, 7)
    records = []
    max_col = max(sheet.max_column, 20)
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        if str(sheet.cell(row, email_col).value or "").strip():
            records.append([sheet.cell(row, col).value for col in range(1, max_col + 1)])
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        for col in range(2, max_col + 1):
            sheet.cell(row, col).value = None
    for offset, values in enumerate(records):
        row = HEADER_ROW + 1 + offset
        for col, value in enumerate(values, start=1):
            if col == 1:
                continue
            cell = sheet.cell(row, col, value)
            cell.font = BODY_FONT
            cell.alignment = CENTER
    _ensure_number_formulas(sheet)


def _append_accepted(sheet, members: list[CommitteeMember], received_by_email: dict[str, datetime]) -> int:
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER, 7)
    existing = _accepted_emails(sheet)
    added = 0
    for member in members:
        email = canonical_email(member.email or "")
        if not email or email in existing:
            continue
        row = _first_empty_accepted_row(sheet, email_col)
        values = _member_row(member, _number_formula(row), received_by_email.get(email))
        _write_accepted_row(sheet, row, values)
        existing.add(email)
        added += 1
    _refresh_generated_accepted_rows(sheet, members, received_by_email)
    _compact_accepted(sheet)
    return added


def _apply_followup_notes(sheet, latest: dict[str, InboundMessage], members: list[CommitteeMember]) -> None:
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER, 7)
    note_col = headers.get("المطلوب لإكمال البيانات", 15)
    accepted = {canonical_email(member.email or "") for member in members}
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        email = _row_email(sheet, row, email_col)
        reply = latest.get(email)
        if not reply or email not in accepted:
            continue
        if canonical_email(reply.from_email or "") != (reply.from_email or "").strip().lower():
            text = re.sub(r"\s+", " ", plain_reply(reply.body_text or reply.snippet or "")).strip()
            if not text:
                continue
            note = str(sheet.cell(row, note_col).value or "")
            addition = f"رد لاحق من البريد البديل: {text[:180]}"
            if addition not in note:
                sheet.cell(row, note_col, f"{note} | {addition}".strip(" |"))
                sheet.cell(row, note_col).font = BODY_FONT
                sheet.cell(row, note_col).alignment = CENTER


def _ensure_reply_bodies(db: Session) -> None:
    try:
        from backend.services.gmail_oauth import get_monitor_message, oauth_connected
    except Exception:
        return
    if not oauth_connected():
        return
    changed = False
    for row in db.query(InboundMessage).all():
        if not _invite_related(row):
            continue
        body = row.body_text or ""
        if body.strip() and "<" not in body:
            continue
        if not row.gmail_message_id:
            continue
        try:
            full = get_monitor_message(row.gmail_message_id)
        except Exception:
            continue
        fetched = (full.get("body") or "").strip()
        if fetched:
            row.body_text = fetched[:8000]
            changed = True
    if changed:
        db.commit()


def _latest_invite_replies(db: Session) -> dict[str, InboundMessage]:
    latest: dict[str, InboundMessage] = {}
    rows = db.query(InboundMessage).order_by(InboundMessage.received_at, InboundMessage.id).all()
    for row in rows:
        email = canonical_email(row.from_email or "")
        if not email or not _invite_related(row):
            continue
        latest[email] = row
    return latest


def _reply_profile(reply: str) -> dict[str, str]:
    rank = ""
    affiliation = ""
    country = ""
    lines = []
    for line in (reply or "").splitlines():
        stripped = re.sub(r"\s+", " ", line).strip(" ,")
        if not stripped:
            continue
        if re.match(r"^(dear|hi|hello)\b", stripped, re.I):
            continue
        lowered = stripped.lower()
        if "baha" in lowered or "faraj" in lowered:
            continue
        if any(token in lowered for token in ("confidential", "disclaimer", "intended solely", "monitored where permitted")):
            continue
        lines.append(stripped)
    cleaned = "\n".join(lines)
    match = RANK_RE.search(cleaned)
    if match:
        rank = re.sub(r"\s+", " ", match.group(1)).strip(" ,")
    for line in lines:
        if AFFIL_RE.search(line):
            affiliation = line
            break
    lowered = (reply or "").lower()
    for token, label in COUNTRY_HINTS:
        if token in lowered:
            country = label
            break
    orcid = ""
    found = ORCID_RE.search(reply or "")
    if found:
        orcid = found.group(0)
    return {"rank": rank, "affiliation": affiliation, "country": country, "orcid": orcid}


def _reply_details(row: InboundMessage, tracks: dict[str, str], kind: str) -> list:
    email = (row.from_email or "").strip().lower()
    reply = plain_reply(row.body_text or row.snippet or "")
    profile = _reply_profile(reply)
    summary = {
        "declined": "اعتذر الأستاذ عن عضوية اللجنة العلمية.",
        "review_only": "وافق على تحكيم البحوث دون قبول عضوية اللجنة.",
        "other": "رد آخر على دعوة اللجنة العلمية.",
    }.get(kind, "")
    snippet = re.sub(r"\s+", " ", reply).strip()
    if snippet:
        summary = f"{summary} {snippet[:180]}".strip()
    return [
        row.from_name or "",
        email,
        profile["rank"],
        profile["affiliation"],
        profile["country"],
        TRACK_AR.get(tracks.get(canonical_email(email), ""), tracks.get(canonical_email(email), "")),
        row.received_at.isoformat(sep=" ", timespec="minutes") if row.received_at else "",
        KIND_AR.get(kind, kind),
        summary[:240],
        reply[:800],
        profile["orcid"],
    ]


def _update_summary(wb, accepted_sheet, declined_count: int, review_count: int, other_count: int) -> None:
    if "الملخص" not in wb.sheetnames:
        summary = wb.create_sheet("الملخص", 0)
        summary["A1"] = "ملخص اللجنة العلمية ICFCMA 2027"
        summary["A1"].font = TITLE_FONT
    else:
        summary = wb["الملخص"]
    headers = _headers(accepted_sheet)
    consent_col = headers.get("إذن نشر الاسم")
    track_col = headers.get("المحور")
    capacity_col = headers.get("الحد الأقصى للبحوث")
    accepted = 0
    published = 0
    pending_consent = 0
    tracks = {label: 0 for label in TRACK_AR.values()}
    capacity_sum = 0
    advisory = 0
    for row in range(HEADER_ROW + 1, accepted_sheet.max_row + 1):
        email = str(accepted_sheet.cell(row, headers.get(EMAIL_HEADER, 7)).value or "").strip()
        if not email:
            continue
        accepted += 1
        consent = str(accepted_sheet.cell(row, consent_col).value or "") if consent_col else ""
        if consent in {"وافق خطياً", "بتأكيد المنظم"}:
            published += 1
        if consent == "بانتظار رده":
            pending_consent += 1
        track = str(accepted_sheet.cell(row, track_col).value or "") if track_col else ""
        if track in tracks:
            tracks[track] += 1
        if capacity_col:
            try:
                capacity_sum += int(accepted_sheet.cell(row, capacity_col).value or 0)
            except (TypeError, ValueError):
                pass
        note = str(accepted_sheet.cell(row, headers.get("المطلوب لإكمال البيانات", 15)).value or "")
        if "استشارة فقط" in note or "للاستشارة فقط" in note:
            advisory += 1
    now = baghdad_now()
    values = {
        "الموافقون": accepted,
        "منهم وافق على نشر اسمه": published,
        "مجموع الحدود القصوى المعلنة للتحكيم": capacity_sum,
        "الموافقون في محور الاقتصاد والمالية": tracks["الاقتصاد والمالية"],
        "الموافقون في محور العلوم الإدارية": tracks["العلوم الإدارية"],
        "الموافقون في محور العلوم المحاسبية": tracks["العلوم المحاسبية"],
        "المحور التكاملي": tracks["المحور التكاملي"],
        "المسار التقني": tracks["المسار التقني"],
        "إذن النشر يحتاج تأكيداً": pending_consent,
        "أعضاء للاستشارة فقط دون تحكيم": advisory,
        "اعتذارات واردة بالبريد": declined_count,
        "ردود تحكيم فقط": review_count,
        "ردود أخرى على الدعوة": other_count,
    }
    labels = {str(summary.cell(row, 1).value or "").strip(): row for row in range(1, summary.max_row + 1)}
    next_row = summary.max_row + 1
    for label, value in values.items():
        row = labels.get(label)
        if not row:
            row = next_row
            next_row += 1
            summary.cell(row, 1, label).font = BODY_FONT
        summary.cell(row, 2, value).font = BODY_FONT
    stamp_row = labels.get("آخر مطابقة 26/12/2026 بتوقيت بغداد")
    stamp_label = f"آخر تحديث من صندوق الوارد {now.strftime('%d/%m/%Y')} بتوقيت بغداد"
    existing_stamp = next((label for label in labels if label.startswith("آخر تحديث من صندوق الوارد")), None)
    if stamp_row:
        summary.cell(stamp_row, 1, stamp_label)
        summary.cell(stamp_row, 2, now.strftime("%H:%M"))
    elif existing_stamp:
        summary.cell(labels[existing_stamp], 1, stamp_label)
        summary.cell(labels[existing_stamp], 2, now.strftime("%H:%M"))
    else:
        summary.cell(next_row, 1, stamp_label)
        summary.cell(next_row, 2, now.strftime("%H:%M"))
    accepted_sheet["A2"] = (
        f"آخر تحديث من صندوق الوارد {now.strftime('%d/%m/%Y')} الساعة {now.strftime('%H:%M')} بتوقيت بغداد"
        " | العضوية وإذن النشر والتحكيم حالات مستقلة."
    )


def refresh_committee_register(db: Session, actor: str = "system") -> dict:
    path = register_file()
    created = not path.exists()
    if created:
        wb = Workbook()
        sheet = wb.active
        sheet.title = SHEET_NAME
        headers = [
            "م",
            "الاسم بالعربية",
            "الاسم بالإنجليزية",
            "اللقب والمنصب",
            "الجامعة أو الجهة",
            "الدولة",
            "البريد الإلكتروني",
            "المحور",
            "التخصص",
            "الحد الأقصى للبحوث",
            "تاريخ الموافقة",
            "إذن نشر الاسم",
            "رسالة الشكر",
            "ORCID",
            "المطلوب لإكمال البيانات",
            "وثائق سكوباس",
            "h-index في سكوباس",
            "استشهادات سكوباس",
            "كل الأعمال (OpenAlex)",
            "تاريخ فحص الأعداد",
        ]
        _style_header(sheet, headers, "سجل الموافقين على عضوية اللجنة العلمية الدولية", "يُحدَّث من ردود البريد وقاعدة اللجنة.", ACCEPTED_WIDTHS)
        wb.save(path)
        wb.close()
    backup = _backup_workbook(path) if path.exists() and not created else None
    _ensure_reply_bodies(db)
    latest = _latest_invite_replies(db)
    received_by_email = {
        email: row.received_at for email, row in latest.items() if row.received_at
    }
    members = (
        db.query(CommitteeMember)
        .filter_by(committee_type="scientific", acceptance_status="confirmed_acceptance")
        .order_by(CommitteeMember.track, CommitteeMember.sort_order, CommitteeMember.id)
        .all()
    )
    accepted_emails = {canonical_email(member.email or "") for member in members}
    tracks = invitation_tracks()
    declined_rows = []
    review_rows = []
    other_rows = []
    for email, row in latest.items():
        kind = classify_other_reply(row)
        if email in accepted_emails or kind == "accepted":
            continue
        details = _reply_details(row, tracks, kind)
        if kind == "declined":
            declined_rows.append(details)
        elif kind == "review_only":
            review_rows.append(details)
        elif kind == "other":
            other_rows.append(details)
    wb = load_workbook(path)
    if SHEET_NAME not in wb.sheetnames:
        wb.close()
        return {"ok": False, "error_ar": "ورقة الموافقون غير موجودة.", "email_sent": False}
    accepted_sheet = wb[SHEET_NAME]
    added = _append_accepted(accepted_sheet, members, received_by_email)
    _apply_followup_notes(accepted_sheet, latest, members)
    other_headers = [
        "م",
        "الاسم",
        "البريد الإلكتروني",
        "اللقب والمنصب",
        "الجامعة أو الجهة",
        "الدولة",
        "المحور",
        "تاريخ الرد",
        "التصنيف",
        "الملخص",
        "تفاصيل الرد",
        "ORCID",
    ]
    note = "الأسماء والتفاصيل مأخوذة من ردود البريد فقط. لا تُختلق بيانات غير واردة في الرسالة."
    for sheet_name, title, rows in (
        (DECLINED_SHEET, "اعتذارات وصلت بالبريد", declined_rows),
        (REVIEW_SHEET, "ردود وافقت على التحكيم فقط", review_rows),
        (OTHER_SHEET, "ردود أخرى على دعوة اللجنة", other_rows),
    ):
        sheet = _ensure_sheet(wb, sheet_name)
        _style_header(sheet, other_headers, title, note)
        numbered = [[index, *values] for index, values in enumerate(rows, start=1)]
        _write_rows(sheet, numbered)
    _update_summary(wb, accepted_sheet, len(declined_rows), len(review_rows), len(other_rows))
    wb.save(path)
    wb.close()
    verified = load_workbook(path, data_only=False)
    accepted_count = 0
    sheet = verified[SHEET_NAME]
    headers = _headers(sheet)
    email_col = headers.get(EMAIL_HEADER)
    for row in range(HEADER_ROW + 1, sheet.max_row + 1):
        if email_col and str(sheet.cell(row, email_col).value or "").strip():
            accepted_count += 1
    verified.close()
    result = {
        "ok": True,
        "path": str(path),
        "created": created,
        "added_accepted": added,
        "accepted_count": accepted_count,
        "declined_count": len(declined_rows),
        "review_only_count": len(review_rows),
        "other_count": len(other_rows),
        "backup": str(backup) if backup else "",
        "updated_at": baghdad_now().isoformat(timespec="seconds"),
        "email_sent": False,
        "note_ar": "تم تحديث سجل Excel من ردود البريد وبيانات اللجنة. لم يُرسل أي بريد.",
    }
    audit(db, actor, "committee_register_refresh", f"accepted={accepted_count}:added={added}")
    return result


def register_status() -> dict:
    path = register_path()
    if not path:
        return {
            "excel_status": "missing",
            "excel_path": "",
            "excel_file": REGISTER_NAME,
            "accepted_count": 0,
            "declined_count": 0,
            "review_only_count": 0,
            "other_count": 0,
        }
    wb = load_workbook(path, data_only=False)

    def count_emails(name: str, email_col: int) -> int:
        if name not in wb.sheetnames:
            return 0
        sheet = wb[name]
        total = 0
        for row in range(HEADER_ROW + 1, sheet.max_row + 1):
            if str(sheet.cell(row, email_col).value or "").strip():
                total += 1
        return total

    payload = {
        "excel_status": "connected",
        "excel_path": str(path),
        "excel_file": path.name,
        "excel_updated_at": datetime.fromtimestamp(path.stat().st_mtime, BAGHDAD).isoformat(timespec="seconds"),
        "accepted_count": count_emails(SHEET_NAME, 7),
        "declined_count": count_emails(DECLINED_SHEET, 3),
        "review_only_count": count_emails(REVIEW_SHEET, 3),
        "other_count": count_emails(OTHER_SHEET, 3),
        "sheets": wb.sheetnames,
    }
    wb.close()
    return payload
