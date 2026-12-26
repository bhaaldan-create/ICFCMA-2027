from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import EdasImport, IntegrationState, Submission, User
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
