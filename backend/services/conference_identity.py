from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.config import ROOT, get_settings
from backend.services.conference_paths import conference_root

TITLE_PATTERNS = [
    r"From Application to Impact:[^\n<]+",
    r"From Impact to Application:[^\n<\"“]+",
    r"First International Conference on Foresight and Challenges in Modern Administration[^\n<]*",
    r"من التطبيق إلى الأثر:[^\n<]+",
    r"المؤتمر الدولي الأول للاستشراف والتحديات في الإدارة الحديثة[^\n<]*",
    r"المؤتمر الدولي الأول لاستشراف تحديات الإدارات المعاصرة[^\n<]*",
]
DATE_PATTERNS = [
    r"Mid-November 2027[^\n<]*",
    r"منتصف تشرين الثاني 2027[^\n<]*",
    r"20[–-]21 October 2027",
    r"16-17 November 2027",
    r"15[–-]17 November 2027",
    r"15–17 November 2027",
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def identity_path() -> Path:
    return get_settings().data_dir / "conference_identity.json"


def _read_text(path: Path, limit: int = 20000) -> str:
    if not path.exists() or not path.is_file():
        return ""
    suffix = path.suffix.lower()
    try:
        if suffix in {".html", ".md", ".txt", ".json", ".csv"}:
            return path.read_text(encoding="utf-8", errors="replace")[:limit]
        if suffix == ".docx":
            from docx import Document

            doc = Document(str(path))
            return "\n".join(p.text for p in doc.paragraphs)[:limit]
    except Exception:
        return ""
    return ""


def _collect_sources() -> list[dict]:
    root = conference_root()
    sources = [
        ("الموقع الإنجليزي", ROOT / "index.html"),
        ("الموقع العربي", ROOT / "ar.html"),
        ("تعليمات المشروع", ROOT / "AGENTS.md"),
        ("تعليمات المجلد الرئيس", root / "AGENTS.md"),
        ("نماذج الخطابات الرسمية", root / "03_المراسلات" / "4-Official-Letters-Templates.docx"),
        ("مسودة دعوة البحوث", root / "03_المراسلات" / "2-Call-for-Papers-DRAFT.docx"),
        ("دعوات 26-12", root / "02_اللجان_العلمية" / "دعوات اللجنة العلمية - 26-12-2026.md"),
        ("مسودة رسائل الشكر", root / "02_اللجان_العلمية" / "رسائل شكر أعضاء اللجنة العلمية - مسودة.docx"),
        ("تعارضات سابقة", root / "11_التقارير" / "DATA_CONFLICTS.xlsx"),
    ]
    collected = []
    for label, path in sources:
        text = _read_text(path)
        if path.suffix.lower() == ".xlsx" and path.exists():
            try:
                from openpyxl import load_workbook

                wb = load_workbook(path, data_only=True, read_only=True)
                rows = []
                for sheet in wb.worksheets:
                    for row in sheet.iter_rows(values_only=True):
                        rows.append(" | ".join("" if v is None else str(v) for v in row))
                wb.close()
                text = "\n".join(rows)[:20000]
            except Exception:
                text = ""
        collected.append({"label": label, "path": str(path), "exists": path.exists(), "text": text})
    return collected


def _unique(values: list[str]) -> list[str]:
    seen = []
    for value in values:
        cleaned = re.sub(r"\s+", " ", value).strip(" .\"'")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def scan_identity() -> dict:
    sources = _collect_sources()
    titles = []
    dates = []
    evidence = []
    for source in sources:
        found_titles = []
        found_dates = []
        for pattern in TITLE_PATTERNS:
            found_titles.extend(re.findall(pattern, source["text"], flags=re.I))
        for pattern in DATE_PATTERNS:
            found_dates.extend(re.findall(pattern, source["text"], flags=re.I))
        found_titles = _unique(found_titles)
        found_dates = _unique(found_dates)
        titles.extend(found_titles)
        dates.extend(found_dates)
        if found_titles or found_dates:
            evidence.append(
                {
                    "label": source["label"],
                    "path": source["path"],
                    "titles": found_titles,
                    "dates": found_dates,
                }
            )
    titles = _unique(titles)
    dates = _unique(dates)
    website_en = next((item["text"] for item in sources if item["label"] == "الموقع الإنجليزي"), "")
    website_ar = next((item["text"] for item in sources if item["label"] == "الموقع العربي"), "")
    verified = {
        "conference_name_en": "From Application to Impact: Managerial and Financial Innovation in the Age of Artificial Intelligence and the Digital Economy",
        "conference_name_ar": "من التطبيق إلى الأثر: الابتكار الإداري والمالي في عصر الذكاء الاصطناعي والاقتصاد الرقمي",
        "conference_date": "Mid-November 2027 (tentative) / منتصف تشرين الثاني 2027 (مبدئياً)",
        "conference_location": "University of Al-Maarif, Ramadi, Iraq / جامعة المعارف، الرمادي، العراق",
        "university": "University of Al-Maarif / جامعة المعارف",
        "college": "College of Administrative and Financial Sciences / كلية العلوم الإدارية والمالية",
        "official_signature": (
            "Dr. Baha Aldan Abdulsattar Faraj / د. بهاء الدين عبدالستار فرج\n"
            "Organizing committee member / عضو اللجنة المنظمة\n"
            "College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq\n"
            "Bha.aldan@uoa.edu.iq"
        ),
        "organizer_orcid": "0000-0002-6776-9995",
        "publication_commitment": "Acceptance for presentation does not guarantee publication.",
        "source": "public website preview pages; dates remain tentative until university approval",
    }
    if verified["conference_name_en"] not in website_en:
        verified["website_en_title_match"] = False
    else:
        verified["website_en_title_match"] = True
    if verified["conference_name_ar"] not in website_ar:
        verified["website_ar_title_match"] = False
    else:
        verified["website_ar_title_match"] = True

    conflicts = []
    if len(titles) > 1:
        conflicts.append(
            {
                "topic_ar": "عنوان المؤتمر",
                "detail_ar": "وُجد أكثر من عنوان في الملفات والموقع. لم يُعتمد عنوان بديل بالتخمين.",
                "values": titles,
            }
        )
    if len(dates) > 1:
        conflicts.append(
            {
                "topic_ar": "تاريخ المؤتمر",
                "detail_ar": "وُجد أكثر من تاريخ. الموقع يذكر منتصف تشرين الثاني 2027 على أنه مبدئي، وملفات أقدم تذكر تواريخ أخرى.",
                "values": dates,
            }
        )
    payload = {
        "generated_at": utcnow().isoformat(),
        "verified": verified,
        "observed_titles": titles,
        "observed_dates": dates,
        "conflicts": conflicts,
        "evidence": evidence,
        "resolution": "pending_administrator_review",
    }
    identity_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_identity() -> dict:
    path = identity_path()
    if not path.exists():
        return scan_identity()
    return json.loads(path.read_text(encoding="utf-8"))


def verified_identity() -> dict:
    return load_identity().get("verified") or scan_identity()["verified"]
