from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import ApprovalRequest, AuditLog, CommitteeMember, Correspondence, EmailOutbox
from backend.services.excel_sync import find_register_row
from backend.services.gmail_oauth import find_sent_message, get_message_text, oauth_connected
from backend.services.templates import validate_outgoing

BATTAL_EMAIL = "ahmed.battall@uoanbar.edu.iq"
BATTAL_SUBJECT = "شكر على تأكيد التحكيم العلمي في ICFCMA 2027"
BATTAL_GMAIL_ID = "1a2b40fe441d0d49"


def reconcile_message(
    db: Session,
    *,
    email: str,
    subject: str,
    gmail_message_id: str = "",
) -> dict:
    member = db.query(CommitteeMember).filter(CommitteeMember.email.ilike(email)).first()
    approval = None
    for row in db.query(ApprovalRequest).order_by(ApprovalRequest.id.desc()).all():
        payload = row.payload_json or ""
        if email.lower() in payload.lower() and subject in payload:
            approval = row
            break
    correspondence = (
        db.query(Correspondence)
        .filter(Correspondence.to_address.ilike(email), Correspondence.subject == subject)
        .order_by(Correspondence.id.desc())
        .first()
    )
    outbox = (
        db.query(EmailOutbox)
        .filter(EmailOutbox.to_address.ilike(email), EmailOutbox.subject == subject)
        .order_by(EmailOutbox.id.desc())
        .first()
    )
    excel = find_register_row(email=email, orcid=member.orcid if member else "")
    sent = None
    body = ""
    gmail_status = "unconfigured"
    if oauth_connected():
        try:
            sent = find_sent_message(email, subject)
            if sent:
                full = get_message_text(sent["id"])
                body = full.get("body") or ""
            gmail_status = "ok"
        except Exception as exc:  # noqa: BLE001
            gmail_status = f"error:{exc}"
    validation = validate_outgoing(subject, body or (outbox.body if outbox else ""))
    audits = (
        db.query(AuditLog)
        .filter(AuditLog.detail.contains(str(outbox.id)) if outbox else AuditLog.action == "gmail_send")
        .order_by(AuditLog.id.desc())
        .limit(10)
        .all()
    )
    excel_updated_automatically = False
    return {
        "email_resent": False,
        "gmail_status": gmail_status,
        "gmail_sent": sent,
        "gmail_id_matches_expected": bool(sent and (not gmail_message_id or sent.get("id") == gmail_message_id)),
        "approval": {
            "id": approval.id,
            "status": approval.status,
            "kind": approval.kind,
            "result_json": approval.result_json,
        }
        if approval
        else None,
        "correspondence": {
            "id": correspondence.id,
            "status": correspondence.status,
            "kind": correspondence.kind,
        }
        if correspondence
        else None,
        "outbox": {
            "id": outbox.id,
            "status": outbox.status,
            "sent_at": outbox.sent_at.isoformat() if outbox and outbox.sent_at else None,
        }
        if outbox
        else None,
        "member": {
            "id": member.id,
            "name_en": member.name_en,
            "thank_you_status": member.thank_you_status,
            "orcid": member.orcid,
        }
        if member
        else None,
        "excel": excel,
        "excel_updated_automatically_at_send": excel_updated_automatically,
        "template_source": "approval_payload_not_an_approved_official_template",
        "template_comparison_ar": "الرسالة المرسلة لم تُنشأ من نموذج رسمي معتمد. مسودة الشكر الموجودة تستخدم عنواناً وتاريخاً قديمين.",
        "signature_check": validation,
        "title_conflict": validation.get("title_conflict"),
        "audit": [{"id": row.id, "action": row.action, "detail": row.detail, "created_at": row.created_at.isoformat()} for row in audits],
        "note_ar": "لم تُعد الرسالة. المزامنة التلقائية مع Excel وقت الإرسال لم تحدث.",
    }


def reconcile_battal(db: Session) -> dict:
    return reconcile_message(
        db,
        email=BATTAL_EMAIL,
        subject=BATTAL_SUBJECT,
        gmail_message_id=BATTAL_GMAIL_ID,
    )
