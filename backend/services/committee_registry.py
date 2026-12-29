from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import CommitteeMember

TRACK_MAP = {
    "العلوم الإدارية": "management",
    "الاقتصاد والمالية": "economics",
    "العلوم المحاسبية": "accounting",
    "المحور التكاملي": "interdisciplinary",
    "المسار التقني": "technical",
}
CONSENT_MAP = {
    "وافق خطياً": "granted_written",
    "بتأكيد المنظم": "granted_organizer",
    "بانتظار رده": "pending",
}


def split_name(name_en: str) -> tuple[str, str]:
    parts = [part for part in (name_en or "").replace("Prof.", "").replace("Dr.", "").replace("Asst.", "").split() if part]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def find_member(db: Session, name_en: str, orcid: str, email: str = "") -> CommitteeMember | None:
    if orcid:
        row = db.query(CommitteeMember).filter_by(orcid=orcid).first()
        if row:
            return row
    if email:
        row = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(email.strip())).first()
        if row:
            return row
    needle = name_en.lower().replace("prof. dr. ", "").replace("prof. ", "").replace("asst. prof. dr. ", "").replace("dr. ", "")
    for row in db.query(CommitteeMember).all():
        hay = row.name_en.lower().replace("prof. dr. ", "").replace("prof. ", "").replace("asst. prof. dr. ", "").replace("dr. ", "")
        if needle and needle == hay:
            return row
    return None


def apply_verified_fields(row: CommitteeMember, payload: dict) -> list[str]:
    conflicts = []
    mapping = {
        "email": payload.get("email") or "",
        "academic_rank": payload.get("academic_rank") or "",
        "orcid": payload.get("orcid") or row.orcid,
        "acceptance_status": payload.get("acceptance_status") or row.acceptance_status,
        "acceptance_evidence": payload.get("acceptance_evidence") or "",
        "publication_consent": payload.get("publication_consent") or "unknown",
        "thank_you_status": payload.get("thank_you_status") or "unknown",
        "edas_status": payload.get("edas_status") or "not_registered",
    }
    if payload.get("reviewer_capacity") is not None:
        mapping["reviewer_capacity"] = payload["reviewer_capacity"]
    given, surname = split_name(payload.get("name_en") or row.name_en)
    mapping["given_name"] = given
    mapping["surname"] = surname
    if payload.get("affiliation_en") and row.affiliation_en and payload["affiliation_en"] != row.affiliation_en:
        conflicts.append(f"affiliation kept as '{row.affiliation_en}'; source also recorded '{payload['affiliation_en']}'")
    if payload.get("name_ar") and not row.name_ar:
        row.name_ar = payload["name_ar"]
    if payload.get("country_en") and not row.country_en:
        row.country_en = payload["country_en"]
    if payload.get("expertise_en") and not row.expertise_en:
        row.expertise_en = payload["expertise_en"]
    if payload.get("track") and not row.track:
        row.track = TRACK_MAP.get(payload["track"], payload["track"])
    for key, value in mapping.items():
        if value in ("", None) and getattr(row, key) not in ("", None):
            continue
        setattr(row, key, value)
    notes = []
    if payload.get("source_notes"):
        notes.append(payload["source_notes"])
    notes.extend(conflicts)
    if notes:
        row.source_notes = " | ".join(notes)
    if "published" in payload and payload.get("published") is not None:
        row.published = bool(payload.get("published"))
    if row.publication_consent == "pending":
        row.published = False
    return conflicts


def upsert_committee_record(db: Session, payload: dict) -> tuple[CommitteeMember, bool, list[str]]:
    row = find_member(db, payload.get("name_en") or "", payload.get("orcid") or "", payload.get("email") or "")
    created = False
    if not row:
        given, surname = split_name(payload.get("name_en") or "")
        row = CommitteeMember(
            committee_type=payload.get("committee_type") or "scientific",
            name_en=payload.get("name_en") or "Unnamed",
            name_ar=payload.get("name_ar") or "",
            published=False,
            given_name=given,
            surname=surname,
        )
        db.add(row)
        created = True
    conflicts = apply_verified_fields(row, payload)
    db.commit()
    db.refresh(row)
    return row, created, conflicts
