from __future__ import annotations

import re

ORCID_RE = re.compile(r"\b(\d{4}-\d{4}-\d{4}-\d{3}[\dX])\b")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)

CLASSIFICATIONS = {
    "committee_membership_accepted": "قبول عضوية اللجنة العلمية",
    "review_only_accepted": "قبول التحكيم فقط",
    "membership_and_review_accepted": "قبول العضوية والتحكيم",
    "declined": "اعتذار",
    "needs_more_information": "طلب معلومات إضافية",
    "conditional_acceptance": "موافقة مشروطة",
    "publication_consent_granted": "إذن نشر الاسم",
    "publication_consent_denied": "رفض نشر الاسم",
    "unclear": "موافقة غير واضحة",
    "other": "غير مصنف",
}


def classify_email(subject: str, body: str) -> str:
    text = f"{subject}\n{body}".lower()
    arabic = f"{subject}\n{body}"
    if any(token in arabic for token in ["لا أوافق على نشر", "لا توافق على نشر", "أرفض نشر"]) or "do not publish" in text:
        return "publication_consent_denied"
    if any(token in arabic for token in ["أوافق على نشر", "يمكن نشر اسمي", "موافق على نشر الاسم"]) or "consent to publish" in text:
        if "اسم" in arabic or "name" in text:
            return "publication_consent_granted"
    if any(token in arabic for token in ["أعتذر", "اعتذار", "لن أتمكن"]) or "decline" in text or "unable to accept" in text:
        return "declined"
    if any(token in arabic for token in ["مشروط", "بشرط"]) or "conditional" in text or "provided that" in text:
        return "conditional_acceptance"
    if any(token in arabic for token in ["أحتاج معلومات", "ما المقصود", "please clarify", "more information"]) or "؟" in arabic and "موافق" not in arabic:
        if any(token in text for token in ["clarify", "question", "information"]) or "استفسار" in arabic:
            return "needs_more_information"
    membership = any(token in arabic for token in ["عضوية", "اللجنة العلمية"]) or "scientific committee" in text or "committee member" in text
    review = any(token in arabic for token in ["تحكيم", "مراجع"]) or "review" in text
    accepted = any(token in arabic for token in ["أوافق", "موافق", "أقبل"]) or "accept" in text or "agree" in text
    if accepted and membership and review:
        return "membership_and_review_accepted"
    if accepted and review and not membership:
        return "review_only_accepted"
    if accepted and membership:
        return "committee_membership_accepted"
    if accepted:
        return "unclear"
    if "thank" in text or "شكر" in arabic:
        return "other"
    return "other"


def extract_committee_member(subject: str, body: str) -> dict:
    text = f"{subject}\n{body}"
    orcid = ORCID_RE.search(text)
    email = EMAIL_RE.search(text)
    name = ""
    affiliation = ""
    country = ""
    track = ""
    for line in text.splitlines():
        lower = line.lower()
        if lower.startswith("name:"):
            name = line.split(":", 1)[1].strip()
        elif lower.startswith("affiliation:"):
            affiliation = line.split(":", 1)[1].strip()
        elif lower.startswith("country:"):
            country = line.split(":", 1)[1].strip()
        elif lower.startswith("track:"):
            track = line.split(":", 1)[1].strip()
    classification = classify_email(subject, body)
    return {
        "name_en": name,
        "affiliation_en": affiliation,
        "country_en": country,
        "track": track,
        "orcid": orcid.group(1) if orcid else "",
        "email": email.group(0) if email else "",
        "classification": classification,
        "classification_ar": CLASSIFICATIONS.get(classification, CLASSIFICATIONS["other"]),
        "untrusted": True,
    }


def draft_thank_you(member: dict, signature: str) -> dict:
    name = member.get("name_en") or member.get("full_name_en") or ""
    return {
        "subject": "",
        "body": "",
        "to_address": member.get("email") or "",
        "status": "missing_official_template",
        "note_ar": "لا يوجد نموذج شكر رسمي معتمد. لن يُختلق نص رسمي. المسودة الموجودة معلّمة draft.",
        "signature": signature,
        "name": name,
    }
