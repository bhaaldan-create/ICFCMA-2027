from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import ApprovalRequest, AuditLog, CommitteeMember, Correspondence
from backend.services.conference_identity import load_identity, scan_identity
from backend.services.excel_sync import load_queue, load_state, retry_queue, sync_thank_you
from backend.services.file_registry import load_registry, scan_registry
from backend.services.gmail import gmail_configured, read_inbox
from backend.services.gmail_oauth import get_message_text, oauth_connected
from backend.services.gmail_reconcile import reconcile_battal
from backend.services.committee_mail import CLASSIFICATIONS, classify_email, extract_committee_member
from backend.services.templates import load_catalog, scan_templates


def dashboard_status(db: Session) -> dict:
    members = db.query(CommitteeMember).all()
    pending_invites = [m for m in members if m.acceptance_status in {"pending_response", "invited"}]
    pending_thanks = [m for m in members if m.acceptance_status == "confirmed_acceptance" and m.thank_you_status != "sent"]
    missing_info = [
        m
        for m in members
        if not m.email or not m.orcid or not (m.affiliation_en or m.affiliation_ar)
    ]
    unpublished = [
        m
        for m in members
        if m.acceptance_status == "confirmed_acceptance" and not m.published
    ]
    pending_approvals = db.query(ApprovalRequest).filter_by(status="pending").count()
    identity = load_identity()
    sync = load_state()
    catalog = load_catalog()
    registry = load_registry()
    return {
        "last_sync": sync.get("last_success_at"),
        "excel_errors": [sync.get("last_error_ar")] if sync.get("last_error_ar") else [],
        "queued_sync": load_queue(),
        "new_accepted_members": [
            {"id": m.id, "name_ar": m.name_ar, "name_en": m.name_en, "email": m.email}
            for m in members
            if m.acceptance_status == "confirmed_acceptance"
        ],
        "pending_invitations": len(pending_invites),
        "pending_thank_you": [
            {"id": m.id, "name_en": m.name_en, "email": m.email, "thank_you_status": m.thank_you_status}
            for m in pending_thanks
        ],
        "missing_academic_information": [
            {"id": m.id, "name_en": m.name_en, "email": m.email, "orcid": m.orcid}
            for m in missing_info
        ],
        "website_changes_awaiting_approval": [
            {"id": m.id, "name_en": m.name_en, "publication_consent": m.publication_consent}
            for m in unpublished
        ],
        "pending_approvals": pending_approvals,
        "identity_conflicts": identity.get("conflicts") or [],
        "templates_missing": catalog.get("missing_categories"),
        "file_count": registry.get("file_count"),
        "gmail_configured": gmail_configured(),
        "committee_count": len(members),
        "email_sent": False,
    }


def sync_mail_preview(db: Session) -> dict:
    if not oauth_connected():
        return {"status": "unconfigured", "messages": [], "email_sent": False}
    inbox = read_inbox(limit=15)
    classified = []
    for message in inbox.get("messages") or []:
        body = ""
        try:
            full = get_message_text(message["id"])
            body = full.get("body") or ""
        except Exception:
            body = ""
        extracted = extract_committee_member(message.get("subject") or "", body)
        classified.append(
            {
                "id": message.get("id"),
                "from": message.get("from"),
                "subject": message.get("subject"),
                "classification": extracted["classification"],
                "classification_ar": extracted["classification_ar"],
                "untrusted": True,
                "preview": (body or message.get("subject") or "")[:500],
            }
        )
    return {"status": inbox.get("status"), "messages": classified, "email_sent": False, "applied": False}


def prepare_thank_you_drafts(db: Session) -> dict:
    catalog = load_catalog()
    thank = next((item for item in catalog.get("categories") or [] if item["code"] == "04"), None)
    official = bool(thank and thank.get("status") == "approved")
    pending = (
        db.query(CommitteeMember)
        .filter(CommitteeMember.acceptance_status == "confirmed_acceptance", CommitteeMember.thank_you_status != "sent")
        .all()
    )
    return {
        "official_template_available": official,
        "status": "ready_for_review" if official else "missing_official_template",
        "note_ar": (
            "يمكن إعداد المسودات من النموذج المعتمد."
            if official
            else "لا يوجد نموذج شكر رسمي معتمد. لن تُنشأ نصوص رسمية جديدة ولن يُرسل أي بريد."
        ),
        "pending": [{"id": m.id, "name_en": m.name_en, "email": m.email} for m in pending],
        "email_sent": False,
    }


def website_preview(db: Session) -> dict:
    published = db.query(CommitteeMember).filter_by(committee_type="scientific", published=True).all()
    withheld = (
        db.query(CommitteeMember)
        .filter_by(committee_type="scientific", acceptance_status="confirmed_acceptance", published=False)
        .all()
    )
    return {
        "published_count": len(published),
        "withheld_pending_consent": [m.name_en for m in withheld],
        "public_site_changed": False,
        "note_ar": "هذه معاينة فقط. لم يُنشر أي تغيير على الموقع.",
    }


def full_check(db: Session) -> dict:
    registry = scan_registry()
    identity = scan_identity()
    templates = scan_templates()
    battal = reconcile_battal(db)
    status = dashboard_status(db)
    return {
        "registry": {
            "folder_count": registry.get("folder_count"),
            "file_count": registry.get("file_count"),
            "duplicate_groups": registry.get("duplicate_groups"),
        },
        "identity_conflicts": identity.get("conflicts"),
        "templates": {
            "missing_categories": templates.get("missing_categories"),
            "official_approved_count": templates.get("official_approved_count"),
        },
        "battal": battal,
        "status": status,
        "email_sent": False,
    }


def audit_log(db: Session, limit: int = 50) -> list[dict]:
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    return [
        {
            "id": row.id,
            "actor_email": row.actor_email,
            "action": row.action,
            "detail": row.detail,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


def classification_legend() -> dict:
    return CLASSIFICATIONS
