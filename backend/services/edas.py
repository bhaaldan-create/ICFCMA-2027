from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import CommitteeMember, EdasImport, IntegrationState, Submission, User
from backend.security import hash_password, new_secret


def edas_configured() -> bool:
    s = get_settings()
    return bool(s.edas_conference_id or s.edas_conference_url)


def edas_status(db: Session) -> dict:
    s = get_settings()
    configured = edas_configured()
    detail = (
        "EDAS has no public REST API. This platform stores the conference identifier and imports chair spreadsheet exports."
        if configured
        else "EDAS conference identifier is not configured. Spreadsheet import remains available."
    )
    _record(db, configured, "configured" if configured else "unconfigured", detail)
    return {
        "name": "edas",
        "configured": configured,
        "status": "configured" if configured else "unconfigured",
        "conference_id": s.edas_conference_id,
        "conference_url": s.edas_conference_url or "https://edas.info/",
        "detail": detail,
        "public_api": False,
    }


def import_edas_csv(db: Session, filename: str, content: str, actor: User) -> dict:
    reader = csv.DictReader(io.StringIO(content))
    imported = 0
    skipped = 0
    for row in reader:
        title = (row.get("title") or row.get("Title") or row.get("paper title") or "").strip()
        if not title:
            skipped += 1
            continue
        edas_id = (row.get("paper") or row.get("Paper") or row.get("id") or row.get("Id") or "").strip()
        existing = None
        if edas_id:
            existing = db.query(Submission).filter_by(edas_paper_id=edas_id).first()
        if existing:
            existing.title = title
            existing.abstract = (row.get("abstract") or row.get("Abstract") or existing.abstract)
            existing.status = (row.get("status") or row.get("Status") or existing.status)
            imported += 1
            continue
        code = f"EDAS-{(edas_id or str(imported + 1)).zfill(4)}"
        if db.query(Submission).filter_by(code=code).first():
            skipped += 1
            continue
        db.add(
            Submission(
                code=code,
                title=title,
                abstract=(row.get("abstract") or row.get("Abstract") or ""),
                keywords=(row.get("keywords") or row.get("Keywords") or ""),
                track=(row.get("track") or row.get("Track") or ""),
                status=(row.get("status") or row.get("Status") or "submitted"),
                submitter_id=actor.id,
                edas_paper_id=edas_id,
            )
        )
        imported += 1
    db.add(EdasImport(filename=filename, rows_imported=imported, notes=f"skipped={skipped}"))
    db.commit()
    return {
        "filename": filename,
        "imported": imported,
        "skipped": skipped,
        "source": "edas_spreadsheet_export",
        "note": "Imported from an EDAS spreadsheet export. No live EDAS API call was made.",
    }


EDAS_MEMBER_COLUMNS = ["email", "role", "title", "givenname", "surname", "affiliation", "type", "country", "track"]
ELIGIBLE_CONSENT = {"granted_written", "granted_organizer"}
COUNTRY_ISO = {
    "iraq": "IQ",
    "العراق": "IQ",
    "germany": "DE",
    "ألمانيا": "DE",
    "united states": "US",
    "usa": "US",
    "الولايات المتحدة": "US",
    "pakistan": "PK",
    "jordan": "JO",
    "الأردن": "JO",
    "australia": "AU",
}


def _eligible_members(db: Session, member_id: int | None = None) -> list[CommitteeMember]:
    query = db.query(CommitteeMember).filter_by(committee_type="scientific", acceptance_status="confirmed_acceptance")
    if member_id is not None:
        query = query.filter_by(id=member_id)
    rows = []
    for row in query.order_by(CommitteeMember.sort_order, CommitteeMember.id).all():
        if row.publication_consent in ELIGIBLE_CONSENT and row.email:
            rows.append(row)
    return rows


def export_edas_members(db: Session, member_id: int | None = None) -> dict:
    settings = get_settings()
    members = _eligible_members(db, member_id)
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=EDAS_MEMBER_COLUMNS)
    writer.writeheader()
    missing = []
    duplicates = []
    seen_email = {}
    for row in members:
        country_key = (row.country_en or row.country_ar or "").strip()
        record = {
            "email": row.email,
            "role": "member",
            "title": row.academic_rank,
            "givenname": row.given_name,
            "surname": row.surname,
            "affiliation": row.affiliation_en,
            "type": "academia",
            "country": COUNTRY_ISO.get(country_key.lower(), COUNTRY_ISO.get(country_key, "")),
            "track": settings.edas_track_id,
        }
        empty = [key for key, value in record.items() if key != "type" and not str(value or "").strip()]
        if empty:
            missing.append({"id": row.id, "name_en": row.name_en, "missing": empty})
        if row.email in seen_email:
            duplicates.append({"email": row.email, "ids": [seen_email[row.email], row.id]})
        else:
            seen_email[row.email] = row.id
        writer.writerow(record)
    return {
        "filename": "icfcma-edas-members.csv",
        "csv": output.getvalue(),
        "conference_id": settings.edas_conference_id,
        "track_id": settings.edas_track_id,
        "count": len(members),
        "member_id": member_id,
        "columns": EDAS_MEMBER_COLUMNS,
        "missing_fields": missing,
        "duplicates": duplicates,
        "note": "Local EDAS spreadsheet only. Nothing was uploaded to live EDAS.",
    }


def export_edas_csv(db: Session) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["paper", "title", "abstract", "keywords", "track", "status"])
    writer.writeheader()
    for row in db.query(Submission).order_by(Submission.id).all():
        writer.writerow(
            {
                "paper": row.edas_paper_id or row.code,
                "title": row.title,
                "abstract": row.abstract,
                "keywords": row.keywords,
                "track": row.track,
                "status": row.status,
            }
        )
    return output.getvalue()


def _record(db: Session, configured: bool, status: str, detail: str) -> None:
    row = db.query(IntegrationState).filter_by(name="edas").first()
    if not row:
        row = IntegrationState(name="edas")
        db.add(row)
    row.configured = configured
    row.last_status = status
    row.last_detail = detail
    row.last_checked_at = datetime.now(timezone.utc)
    db.commit()


def ensure_import_user_password() -> str:
    return hash_password(new_secret())
