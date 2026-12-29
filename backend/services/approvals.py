from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.audit import audit
from backend.models import ApprovalRequest, CommitteeMember, ContentBlock, Correspondence, Submission, User
from backend.serialize import committee_dict, content_dict
from backend.services.gmail import queue_email, send_outbox_item


def create_approval(db: Session, kind: str, payload: dict, requested_by: str) -> ApprovalRequest:
    row = ApprovalRequest(
        kind=kind,
        payload_json=json.dumps(payload, ensure_ascii=False),
        status="pending",
        requested_by=requested_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, requested_by, "approval_requested", f"{kind}:{row.id}")
    return row


def approval_dict(row: ApprovalRequest) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "payload": json.loads(row.payload_json or "{}"),
        "status": row.status,
        "requested_by": row.requested_by,
        "decided_by": row.decided_by,
        "decision_note": row.decision_note,
        "result": json.loads(row.result_json) if row.result_json else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
    }


def reject_approval(db: Session, row: ApprovalRequest, actor: str, note: str = "") -> ApprovalRequest:
    if row.status != "pending":
        raise ValueError("Approval is not pending")
    row.status = "rejected"
    row.decided_by = actor
    row.decision_note = note
    row.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    audit(db, actor, "approval_rejected", str(row.id))
    return row


def approve_approval(db: Session, row: ApprovalRequest, actor: str, note: str = "") -> ApprovalRequest:
    if row.status != "pending":
        raise ValueError("Approval is not pending")
    payload = json.loads(row.payload_json or "{}")
    result = _apply(db, row.kind, payload, actor)
    row.status = "approved"
    row.decided_by = actor
    row.decision_note = note
    row.result_json = json.dumps(result, ensure_ascii=False)
    row.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    audit(db, actor, "approval_approved", f"{row.kind}:{row.id}")
    return row


def _apply(db: Session, kind: str, payload: dict, actor: str) -> dict:
    if kind == "committee_upsert":
        from backend.services.committee_registry import upsert_committee_record

        member_id = payload.get("id")
        row = db.get(CommitteeMember, member_id) if member_id else None
        if row:
            for field in [
                "committee_type",
                "track",
                "name_en",
                "name_ar",
                "affiliation_en",
                "affiliation_ar",
                "country_en",
                "country_ar",
                "expertise_en",
                "expertise_ar",
                "orcid",
                "email",
                "academic_rank",
                "acceptance_status",
                "acceptance_evidence",
                "publication_consent",
                "participation_role",
                "reviewer_capacity",
                "role_note_en",
                "role_note_ar",
                "published",
                "sort_order",
            ]:
                if field in payload and payload[field] not in (None, ""):
                    setattr(row, field, payload[field])
            if row.publication_consent == "pending":
                row.published = False
            db.commit()
            db.refresh(row)
            return committee_dict(row)
        saved, created, conflicts = upsert_committee_record(db, payload)
        result = committee_dict(saved)
        result["created"] = created
        result["conflicts"] = conflicts
        return result
    if kind == "committee_delete":
        row = db.get(CommitteeMember, int(payload["id"]))
        if not row:
            raise ValueError("Committee member not found")
        db.delete(row)
        db.commit()
        return {"deleted": payload["id"]}
    if kind == "content_upsert":
        row = db.query(ContentBlock).filter_by(key=payload["key"], lang=payload["lang"]).first()
        if not row:
            row = ContentBlock(key=payload["key"], lang=payload["lang"])
            db.add(row)
        row.title = payload.get("title", "")
        row.body = payload.get("body", "")
        row.published = bool(payload.get("published", True))
        db.commit()
        db.refresh(row)
        return content_dict(row)
    if kind == "email_send":
        from backend.models import EmailOutbox

        existing = (
            db.query(EmailOutbox)
            .filter(
                EmailOutbox.to_address == payload["to_address"],
                EmailOutbox.subject == payload["subject"],
                EmailOutbox.status.in_(["sent", "sent_unverified", "duplicate_prevented"]),
            )
            .order_by(EmailOutbox.id.desc())
            .first()
        )
        if existing:
            item = existing
            item.error = "A matching message was already sent. Delivery was not retried."
        else:
            from backend.services.templates import validate_outgoing

            check = validate_outgoing(payload["subject"], payload["body"])
            if check.get("unresolved"):
                raise ValueError(check.get("reason_ar") or "Unresolved placeholders")
            item = queue_email(db, payload["to_address"], payload["subject"], payload["body"])
            if payload.get("send_now"):
                item = send_outbox_item(db, item)
                if item.status in {"sent", "sent_unverified", "duplicate_prevented"}:
                    from backend.services.excel_sync import sync_thank_you

                    subject = payload.get("subject") or ""
                    from backend.services.test_mode import TEST_RECIPIENT, is_enabled

                    if is_enabled() and (payload.get("to_address") or "").strip().lower() == TEST_RECIPIENT:
                        sync = {"ok": True, "skipped": True, "reason": "test_mode_separate_workbook", "email_resent": False}
                    elif "شكر" in subject or "thank" in subject.lower():
                        sync = sync_thank_you(
                            db,
                            payload["to_address"],
                            payload.get("orcid") or "",
                            actor,
                            mode="automatic_after_send",
                        )
                    else:
                        sync = {"ok": True, "skipped": True, "email_resent": False}
                else:
                    sync = {"ok": False, "skipped": True, "email_resent": False}
        correspondence = Correspondence(
            submission_id=payload.get("submission_id"),
            kind=payload.get("kind", "general"),
            to_address=payload["to_address"],
            subject=payload["subject"],
            body=payload["body"],
            status=item.status,
            email_outbox_id=item.id,
        )
        db.add(correspondence)
        db.commit()
        db.refresh(correspondence)
        gmail_message_id = getattr(item, "gmail_message_id", None)
        audit(
            db,
            actor,
            "gmail_send",
            f"approval_email:{item.id}:{item.status}:{gmail_message_id or item.error or 'no-sent-id'}",
        )
        result = {
            "correspondence_id": correspondence.id,
            "email_id": item.id,
            "status": item.status,
            "error": item.error,
            "gmail_message_id": gmail_message_id,
            "to_address": item.to_address,
            "subject": item.subject,
        }
        if "sync" in locals():
            result["excel_sync"] = sync
        return result
    if kind == "acceptance_track":
        submission = db.get(Submission, int(payload["submission_id"]))
        if not submission:
            raise ValueError("Submission not found")
        status = payload.get("status", "accepted")
        if status not in {"accepted", "rejected", "minor_revision", "major_revision"}:
            raise ValueError("Invalid decision status")
        submission.status = status
        submission.decision_note = payload.get("decision_note", "")
        db.commit()
        email_result = None
        if payload.get("notify") and payload.get("to_address"):
            subject = payload.get("subject") or f"ICFCMA 2027 decision for {submission.code}"
            body = payload.get("body") or (
                f"Decision for {submission.code}: {status}. "
                "Acceptance for presentation does not guarantee publication."
            )
            item = queue_email(db, payload["to_address"], subject, body)
            if payload.get("send_now"):
                item = send_outbox_item(db, item)
            correspondence = Correspondence(
                submission_id=submission.id,
                kind="acceptance" if status == "accepted" else "decision",
                to_address=payload["to_address"],
                subject=subject,
                body=body,
                status=item.status,
                email_outbox_id=item.id,
            )
            db.add(correspondence)
            db.commit()
            email_result = {"status": item.status, "error": item.error, "correspondence_id": correspondence.id}
        return {"submission_id": submission.id, "status": submission.status, "email": email_result}
    if kind == "automation_review":
        return {"reviewed": True, "workflow": payload.get("workflow"), "draft_id": payload.get("draft_id")}
    if kind == "automation_workflow":
        from backend.services.automation import update_workflow, workflow_dict

        row = update_workflow(db, payload["key"], payload, actor)
        return workflow_dict(row)
    if kind == "automation_external":
        from backend.services.automation import authorize_external_actions

        return authorize_external_actions(db, actor, bool(payload.get("authorized")))
    if kind == "inbound_update":
        from backend.services.gmail_monitor import apply_inbound_update

        return apply_inbound_update(db, payload, actor)
    raise ValueError(f"Unknown approval kind: {kind}")


def correspondence_dict(row: Correspondence) -> dict:
    return {
        "id": row.id,
        "submission_id": row.submission_id,
        "kind": row.kind,
        "to_address": row.to_address,
        "subject": row.subject,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
