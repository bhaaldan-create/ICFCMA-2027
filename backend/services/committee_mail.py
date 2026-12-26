from __future__ import annotations

import re

ORCID_RE = re.compile(r"\b(\d{4}-\d{4}-\d{4}-\d{3}[\dX])\b")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)


def classify_email(subject: str, body: str) -> str:
    text = f"{subject}\n{body}".lower()
    if "accept" in text and ("committee" in text or "scientific" in text):
        return "committee_acceptance"
    if "thank" in text:
        return "thank_you"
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
    return {
        "name_en": name,
        "affiliation_en": affiliation,
        "country_en": country,
        "track": track,
        "orcid": orcid.group(1) if orcid else "",
        "email": email.group(0) if email else "",
        "classification": classify_email(subject, body),
    }


def draft_thank_you(member: dict, signature: str) -> dict:
    name = member.get("name_en") or "Colleague"
    orcid = member.get("orcid") or "not provided"
    body = (
        f"Dear {name},\n\n"
        "Thank you for accepting the invitation to serve on the ICFCMA 2027 scientific committee. "
        f"We recorded your ORCID iD as {orcid}.\n\n"
        "Acceptance for presentation does not guarantee publication.\n\n"
        f"{signature}\n"
    )
    return {
        "subject": "Thank you for joining the ICFCMA 2027 scientific committee",
        "body": body,
        "to_address": member.get("email") or "",
    }
