from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.services.conference_identity import verified_identity
from backend.services.conference_paths import conference_root

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
BRACKET_RE = re.compile(r"\[[^\]\n]{2,80}\]")

CATEGORIES = [
    ("01", "دعوات اللجنة العلمية", "scientific_committee_invitations"),
    ("02", "إقرار العضوية", "membership_acknowledgment"),
    ("03", "إقرار قبول التحكيم", "reviewer_acceptance_acknowledgment"),
    ("04", "رسائل الشكر", "thank_you_letters"),
    ("05", "رسائل التذكير", "reminders"),
    ("06", "إقرار استلام البحث", "paper_submission_acknowledgment"),
    ("07", "نتائج الفحص الأولي", "preliminary_screening_results"),
    ("08", "إسناد البحث للمحكم", "reviewer_assignment"),
    ("09", "طلبات التعديل", "revision_requests"),
    ("10", "قرارات القبول", "acceptance_decisions"),
    ("11", "قرارات الرفض", "rejection_decisions"),
    ("12", "مراسلات الناشرين", "publisher_correspondence"),
    ("13", "الشهادات", "certificates"),
    ("14", "المراسلات الجامعية الرسمية", "official_university_correspondence"),
]

VARIABLES = [
    "academic_title",
    "full_name_ar",
    "full_name_en",
    "university",
    "college",
    "department",
    "country",
    "email",
    "specialization",
    "committee_role",
    "review_capacity",
    "conference_name_ar",
    "conference_name_en",
    "conference_date",
    "conference_location",
    "paper_id",
    "paper_title",
    "review_deadline",
    "official_signature",
    "organizer_orcid",
]

SOURCE_MAP = {
    "01": [
        ("03_المراسلات/4-Official-Letters-Templates.docx", "en", "source_template_unapproved"),
        ("03_المراسلات/نص_دعوة_المرشحين_الجدد_1.docx", "en", "draft"),
        ("02_اللجان_العلمية/دعوات اللجنة العلمية - 26-12-2026.md", "en", "draft"),
        ("02_اللجان_العلمية/دعوات جديدة للجنة العلمية - مسودة 18-12-2026.docx", "undetermined", "draft"),
    ],
    "04": [
        ("02_اللجان_العلمية/رسائل شكر أعضاء اللجنة العلمية - مسودة.docx", "en", "draft"),
    ],
    "12": [
        ("04_الناشرون_والنشر/5-Springer-Series-Cover-Emails.md", "en", "draft"),
        ("04_الناشرون_والنشر/Journal-of-Forecasting-Cover-Email.md", "en", "draft"),
        ("04_الناشرون_والنشر/8-Messages-To-Send.docx", "en", "draft"),
    ],
    "14": [
        ("03_المراسلات/4-Official-Letters-Templates.docx", "en", "source_template_unapproved"),
        ("01_الإدارة_والموافقات/3-كتاب العميد إلى رئيس الجامعة.docx", "ar", "pending_signature"),
        ("01_الإدارة_والموافقات/5-كتاب موافقة الجامعة للتوقيع.pdf", "ar", "pending_signature"),
        ("04_الناشرون_والنشر/5-University-Approval-Letter-FOR-SIGNATURE.docx", "en", "pending_signature"),
    ],
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def catalog_path() -> Path:
    return get_settings().data_dir / "template_catalog.json"


def usage_path() -> Path:
    return get_settings().data_dir / "template_usage.json"


def _read_source(path: Path) -> str:
    if not path.exists():
        return ""
    suffix = path.suffix.lower()
    try:
        if suffix in {".md", ".txt", ".html"}:
            return path.read_text(encoding="utf-8", errors="replace")
        if suffix == ".docx":
            from docx import Document

            doc = Document(str(path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            return "\n".join(parts)
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            return "\n".join((page.extract_text() or "") for page in reader.pages[:8])
    except Exception as exc:  # noqa: BLE001
        return f"[read_error] {exc}"
    return ""


def _variables_in(text: str) -> list[str]:
    found = PLACEHOLDER_RE.findall(text or "")
    ordered = []
    for name in found:
        if name not in ordered:
            ordered.append(name)
    return ordered


def _approval_status(path: Path, declared: str, text: str) -> str:
    name = path.name
    lowered = f"{name}\n{text[:500]}".lower()
    if "مسودة" in name or "draft" in lowered or "لم يُرسل" in text or "not yet released" in lowered:
        return "draft"
    if "for-signature" in lowered or "للتوقيع" in name:
        return "pending_signature"
    if declared == "source_template_unapproved":
        return "source_template_unapproved"
    return declared or "unverified"


def scan_templates() -> dict:
    root = conference_root()
    usage = load_usage()
    categories = []
    official_count = 0
    draft_count = 0
    missing_count = 0
    for code, name_ar, key in CATEGORIES:
        entries = []
        for relative, language, declared in SOURCE_MAP.get(code, []):
            path = root / relative
            text = _read_source(path) if path.exists() else ""
            status = _approval_status(path, declared, text) if path.exists() else "missing"
            if status == "draft":
                draft_count += 1
            entries.append(
                {
                    "name": path.name if path.exists() else relative,
                    "language": language,
                    "source_file": str(path),
                    "exists": path.exists(),
                    "mtime": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat() if path.exists() else None,
                    "approval_status": status,
                    "variables": _variables_in(text) or ["none_in_source_wording"],
                    "preview": text[:1800],
                    "version": path.stat().st_mtime_ns if path.exists() else None,
                    "usage_history": [row for row in usage if row.get("source_file") == str(path)],
                    "bracket_placeholders": BRACKET_RE.findall(text)[:20],
                    "official": False,
                }
            )
        present = [item for item in entries if item["exists"]]
        if not present:
            missing_count += 1
            status = "missing"
        elif any(item["approval_status"] == "approved" for item in present):
            official_count += 1
            status = "approved"
        elif any(item["approval_status"] == "draft" for item in present):
            status = "draft_only"
        else:
            status = present[0]["approval_status"]
        categories.append(
            {
                "code": code,
                "name_ar": name_ar,
                "key": key,
                "status": status,
                "templates": entries,
            }
        )
    payload = {
        "generated_at": utcnow().isoformat(),
        "conference_root": str(root),
        "official_approved_count": official_count,
        "draft_count": draft_count,
        "missing_categories": missing_count,
        "required_variables": VARIABLES,
        "categories": categories,
        "note_ar": "لا يُعتمد أي مسودة كنموذج رسمي دون دليل موافقة. النماذج الناقصة معلّمة missing.",
    }
    catalog_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_catalog() -> dict:
    path = catalog_path()
    if not path.exists():
        return scan_templates()
    return json.loads(path.read_text(encoding="utf-8"))


def load_usage() -> list[dict]:
    path = usage_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def record_usage(entry: dict) -> None:
    rows = load_usage()
    rows.append(entry)
    usage_path().write_text(json.dumps(rows[-200:], ensure_ascii=False, indent=2), encoding="utf-8")


def unresolved_placeholders(text: str) -> list[str]:
    return _variables_in(text)


def render_template(body: str, values: dict, language: str = "ar") -> dict:
    identity = verified_identity()
    merged = {**{key: identity.get(key, "") for key in VARIABLES}, **{k: v for k, v in values.items() if v not in (None, "")}}
    missing_required = [key for key in VARIABLES if not str(merged.get(key) or "").strip() and f"{{{{{key}}}}}" in body]
    rendered = body
    for key, value in merged.items():
        rendered = rendered.replace("{{" + key + "}}", str(value))
        rendered = rendered.replace("{{ " + key + " }}", str(value))
    leftover = unresolved_placeholders(rendered)
    blocked = bool(leftover or missing_required)
    direction = "rtl" if language == "ar" else "ltr"
    return {
        "ok": not blocked,
        "blocked": blocked,
        "language": language,
        "direction": direction,
        "body": rendered,
        "unresolved": leftover,
        "missing_required": missing_required,
        "reason_ar": "الرسالة تحتوي متغيرات غير محلولة ولا يجوز إرسالها." if blocked else "",
    }


def validate_outgoing(subject: str, body: str) -> dict:
    leftover = unresolved_placeholders(f"{subject}\n{body}")
    signature_ok = any(token in body for token in ["Bha.aldan@uoa.edu.iq", "بهاء", "Baha Aldan"])
    identity = verified_identity()
    title_conflict = False
    observed_old = [
        "Foresight and Challenges in Modern Administration",
        "From Impact to Application",
        "From Application to Impact: Administrative and Financial Innovation",
        "20–21 October 2027",
        "20-21 October 2027",
        "16-17 November 2027",
        "16 and 17 November 2027",
        "للاستشراف والتحديات في الإدارة الحديثة",
        "الاستشراف والتحديات في الإدارة الحديثة",
        "الإدارة الحديثة",
        "لاستشراف تحديات الإدارات المعاصرة",
        "تحديات الإدارات المعاصرة",
    ]
    current_titles = [identity.get("conference_name_en", ""), identity.get("conference_name_ar", "")]
    haystack = f"{subject}\n{body}"
    if any(old in haystack for old in observed_old) and not any(title and title in haystack for title in current_titles):
        title_conflict = True
    return {
        "ok": not leftover,
        "unresolved": leftover,
        "signature_present": signature_ok,
        "title_conflict": title_conflict,
        "reason_ar": "الرسالة تحتوي متغيرات غير محلولة." if leftover else "",
        "signature_warning_ar": "" if signature_ok else "التوقيع الرسمي غير موجود في نص الرسالة.",
    }
