from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import ROOT, get_settings
from backend.models import CommitteeMember, Correspondence, EmailOutbox
from backend.serialize import committee_dict
from backend.services.approvals import create_approval
from backend.services.committee_mail import classify_email, draft_thank_you, extract_committee_member
from backend.services.committee_registry import find_member, upsert_committee_record
from backend.services.conference_paths import register_path as official_register_path
from backend.services.edas import export_edas_members
from backend.services.gmail import gmail_configured, read_inbox

REGISTER_NAME = "سجل الموافقين - اللجنة العلمية ICFCMA 2027.xlsx"
SIGNATURE = (
    "Dr. Baha Aldan Abdulsattar Faraj\n"
    "Organizing committee member\n"
    "College of Administrative and Financial Sciences, University of Al-Maarif, Ramadi, Iraq\n"
    "Bha.aldan@uoa.edu.iq"
)
CONSENT_OK = {"granted_written", "granted_organizer"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def register_path() -> Path | None:
    found = official_register_path()
    if found:
        return found
    candidates = [
        ROOT.parent / "02_اللجان_العلمية" / REGISTER_NAME,
        ROOT / "02_اللجان_العلمية" / REGISTER_NAME,
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def detect_duplicate(db: Session, payload: dict) -> dict:
    email = (payload.get("email") or "").strip().lower()
    orcid = (payload.get("orcid") or "").strip()
    name = payload.get("name_en") or ""
    matches = []
    if email:
        matches.extend(db.query(CommitteeMember).filter(CommitteeMember.email.ilike(email)).all())
    if orcid:
        matches.extend(db.query(CommitteeMember).filter_by(orcid=orcid).all())
    named = find_member(db, name, orcid)
    if named:
        matches.append(named)
    unique = {row.id: row for row in matches}
    return {
        "duplicate": bool(unique),
        "matches": [committee_dict(row) for row in unique.values()],
    }


def _thank_you_exists(db: Session, email: str) -> bool:
    if not email:
        return False
    existing = (
        db.query(Correspondence)
        .filter(Correspondence.to_address.ilike(email), Correspondence.kind == "thank_you")
        .first()
    )
    if existing:
        return True
    outbox = db.query(EmailOutbox).filter(EmailOutbox.to_address.ilike(email), EmailOutbox.subject.ilike("%Thank you%")).first()
    return bool(outbox)


def prepare_thank_you(db: Session, member: CommitteeMember) -> dict:
    if member.thank_you_status == "sent" or _thank_you_exists(db, member.email):
        return {
            "member_id": member.id,
            "email": member.email,
            "status": "already_prepared_or_sent",
            "duplicate_prevented": True,
        }
    if not member.email:
        return {"member_id": member.id, "status": "missing_email", "duplicate_prevented": False}
    draft = draft_thank_you(committee_dict(member), SIGNATURE)
    if draft.get("status") == "missing_official_template":
        return {
            "member_id": member.id,
            "email": member.email,
            "status": "missing_official_template",
            "duplicate_prevented": False,
            "sent": False,
            "note_ar": draft.get("note_ar"),
        }
    row = Correspondence(
        kind="thank_you",
        to_address=draft["to_address"],
        subject=draft["subject"],
        body=draft["body"],
        status="draft",
    )
    db.add(row)
    member.thank_you_status = "draft"
    db.commit()
    db.refresh(row)
    return {
        "member_id": member.id,
        "correspondence_id": row.id,
        "to_address": row.to_address,
        "subject": row.subject,
        "status": "draft",
        "sent": False,
        "duplicate_prevented": False,
    }


def _gmail_acceptances(db: Session) -> dict:
    if not gmail_configured():
        return {"status": "unconfigured", "messages": [], "extracted": []}
    inbox = read_inbox(limit=20)
    extracted = []
    for message in inbox.get("messages") or []:
        header = message.get("header") or ""
        if classify_email(header, header) != "committee_acceptance":
            continue
        extracted.append(extract_committee_member(header, header))
    return {"status": inbox.get("status"), "messages": inbox.get("messages") or [], "extracted": extracted}


def _website_preview(db: Session) -> dict:
    published = (
        db.query(CommitteeMember)
        .filter_by(committee_type="scientific", published=True)
        .order_by(CommitteeMember.sort_order, CommitteeMember.id)
        .all()
    )
    withheld = (
        db.query(CommitteeMember)
        .filter_by(committee_type="scientific", acceptance_status="confirmed_acceptance", published=False)
        .all()
    )
    return {
        "published_count": len(published),
        "published_names": [row.name_en for row in published],
        "withheld_pending_consent": [row.name_en for row in withheld],
    }


def process_verified_acceptance(db: Session, payload: dict, actor: str = "automation") -> dict:
    duplicate = detect_duplicate(db, payload)
    row, created, conflicts = upsert_committee_record(db, payload)
    website_approval = None
    if (
        row.publication_consent in CONSENT_OK
        and row.participation_role != "reviewer_only"
        and not row.published
    ):
        website_approval = create_approval(
            db,
            "committee_upsert",
            {
                "id": row.id,
                "committee_type": row.committee_type,
                "name_en": row.name_en,
                "published": True,
            },
            actor,
        )
    elif row.publication_consent == "pending":
        row.published = False
        db.commit()
    thank_you = prepare_thank_you(db, row)
    audit(db, actor, "committee_acceptance_processed", f"{row.id}:{row.email}")
    return {
        "created": created,
        "duplicate_prevented": duplicate["duplicate"] and not created,
        "conflicts": conflicts,
        "member": committee_dict(row),
        "website_approval_id": website_approval.id if website_approval else None,
        "website_published": bool(row.published),
        "thank_you": thank_you,
    }


def run_acceptance_workflow(db: Session, actor: str = "automation", member_email: str = "") -> dict:
    settings = get_settings()
    gmail = _gmail_acceptances(db)
    query = db.query(CommitteeMember).filter_by(acceptance_status="confirmed_acceptance")
    if member_email:
        query = query.filter(CommitteeMember.email.ilike(member_email))
    members = query.order_by(CommitteeMember.id).all()
    processed = []
    for member in members:
        payload = {
            "name_en": member.name_en,
            "name_ar": member.name_ar,
            "email": member.email,
            "orcid": member.orcid,
            "academic_rank": member.academic_rank,
            "affiliation_en": member.affiliation_en,
            "country_en": member.country_en,
            "expertise_en": member.expertise_en,
            "track": member.track,
            "acceptance_status": member.acceptance_status,
            "acceptance_evidence": member.acceptance_evidence,
            "publication_consent": member.publication_consent,
            "reviewer_capacity": member.reviewer_capacity,
            "thank_you_status": member.thank_you_status,
            "edas_status": member.edas_status,
            "committee_type": member.committee_type,
        }
        processed.append(process_verified_acceptance(db, payload, actor))
    export = export_edas_members(db)
    report = {
        "generated_at": utcnow().isoformat(),
        "gmail": {"status": gmail["status"], "extracted": len(gmail["extracted"])},
        "register": str(register_path()) if register_path() else None,
        "processed": [
            {
                "id": item["member"]["id"],
                "name_en": item["member"]["name_en"],
                "email": item["member"]["email"],
                "created": item["created"],
                "duplicate_prevented": item["duplicate_prevented"],
                "published": item["website_published"],
                "participation_role": item["member"].get("participation_role"),
                "thank_you": item["thank_you"]["status"],
            }
            for item in processed
        ],
        "website_preview": _website_preview(db),
        "edas_export": {
            "conference_id": export["conference_id"],
            "track_id": export["track_id"],
            "count": export["count"],
            "filename": export["filename"],
            "note": export["note"],
        },
        "external_action": "not_taken",
        "email_sent": False,
        "live_edas_upload": False,
    }
    report_dir = settings.data_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    path = report_dir / f"committee-acceptance-{stamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    export_path = settings.data_dir / "reports" / f"edas-members-{stamp}.csv"
    export_path.write_text(export["csv"], encoding="utf-8")
    report["report_file"] = path.name
    report["edas_file"] = export_path.name
    report["member_count"] = db.query(CommitteeMember).count()
    return report
