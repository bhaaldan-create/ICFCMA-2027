from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import AuditLog, CommitteeMember, ContentBlock, Publisher, User
from backend.security import hash_password, require_csrf, require_permission
from backend.seed import ensure_site_content
from backend.serialize import committee_dict, content_dict, publisher_dict, user_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UserIn(BaseModel):
    email: EmailStr
    full_name: str = ""
    password: str
    role: str = "author"
    orcid: str = ""


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    orcid: str | None = None
    password: str | None = None


class ContentIn(BaseModel):
    key: str
    lang: str
    title: str = ""
    body: str = ""
    published: bool = True


class CommitteeIn(BaseModel):
    committee_type: str
    track: str = ""
    name_en: str
    name_ar: str = ""
    affiliation_en: str = ""
    affiliation_ar: str = ""
    country_en: str = ""
    country_ar: str = ""
    expertise_en: str = ""
    expertise_ar: str = ""
    orcid: str = ""
    role_note_en: str = ""
    role_note_ar: str = ""
    published: bool = True
    sort_order: int = 0
    email: str = ""
    academic_rank: str = ""
    given_name: str = ""
    surname: str = ""
    scopus_id: str = ""
    acceptance_status: str = "pending_response"
    acceptance_evidence: str = ""
    publication_consent: str = "unknown"
    reviewer_capacity: int | None = None
    edas_status: str = "unknown"
    thank_you_status: str = "unknown"
    source_notes: str = ""
    participation_role: str = "scientific"
    invitation_date: str = ""
    college: str = ""
    department: str = ""
    scopus_documents: int | None = None
    h_index: int | None = None
    citations: int | None = None
    openalex_works: int | None = None
    metrics_source: str = ""
    metrics_checked_on: str = ""


class PublisherIn(BaseModel):
    name: str
    contact_email: str = ""
    website: str = ""
    status: str = "prospect"
    notes: str = ""
    written_confirmation: bool = False
    series_or_journal: str = ""
    contact_person: str = ""
    submission_date: str = ""
    response_date: str = ""
    requirements: str = ""
    estimated_costs: str = ""
    indexing_evidence: str = ""
    contract_status: str = "none"
    next_action: str = ""


@router.get("/dashboard")
def dashboard(user: User = Depends(require_permission("admin")), db: Session = Depends(get_db)):
    from backend.models import EmailOutbox, IntegrityReport, Review, Submission

    from datetime import datetime, timezone

    from backend.models import ApprovalRequest, AuditLog
    from backend.services.automation import control_center_state
    from backend.services.edas import edas_status
    from backend.services.gmail import gmail_configured, inbox_status
    from backend.services.ollama import ollama_status

    today = datetime.now(timezone.utc).date().isoformat()
    logs = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(40).all()
    errors = [
        {"id": row.id, "action": row.action, "detail": row.detail, "created_at": row.created_at.isoformat() if row.created_at else None}
        for row in logs
        if "fail" in (row.action or "").lower() or "error" in (row.action or "").lower() or "failed" in (row.detail or "").lower()
    ]
    automation = control_center_state(db)
    return {
        "users": db.query(User).count(),
        "submissions": db.query(Submission).count(),
        "reviews": db.query(Review).count(),
        "integrity_reports": db.query(IntegrityReport).count(),
        "committee_members": db.query(CommitteeMember).count(),
        "publishers": db.query(Publisher).count(),
        "content_blocks": db.query(ContentBlock).count(),
        "pending_approvals": db.query(ApprovalRequest).filter_by(status="pending").count(),
        "gmail": "configured" if gmail_configured() else "unconfigured",
        "inbox": inbox_status(),
        "edas": edas_status(db).get("status"),
        "ollama": ollama_status(db).get("status"),
        "automation": automation,
        "errors": errors[:10],
        "completed_operations": automation.get("history", [])[:10],
        "daily_report": {
            "date": today,
            "runs_today": len([row for row in automation.get("history", []) if str(row.get("created_at") or "").startswith(today)]),
            "pending_approvals": db.query(ApprovalRequest).filter_by(status="pending").count(),
            "draft_only": automation.get("draft_only"),
            "external_actions_authorized": automation.get("external_actions_authorized"),
        },
        "committee_status": {
            "total": db.query(CommitteeMember).count(),
            "confirmed_acceptance": db.query(CommitteeMember).filter_by(acceptance_status="confirmed_acceptance").count(),
            "pending_response": db.query(CommitteeMember).filter_by(acceptance_status="pending_response").count(),
            "published": db.query(CommitteeMember).filter_by(published=True).count(),
            "publication_consent_pending": db.query(CommitteeMember).filter_by(publication_consent="pending").count(),
        },
        "publisher_status": {
            "total": db.query(Publisher).count(),
            "confirmed": db.query(Publisher).filter_by(written_confirmation=True).count(),
            "unconfirmed": db.query(Publisher).filter_by(written_confirmation=False).count(),
        },
        "manuscript_status": {
            "total": db.query(Submission).count(),
            "reviews": db.query(Review).count(),
        },
        "pending_correspondence": db.query(EmailOutbox).filter(EmailOutbox.status.in_(["queued", "queued_unconfigured"])).count(),
        "upcoming_deadlines": [
            {"item": "Full paper submissions", "value": "May–July 2027", "status": "provisional"},
            {"item": "Peer review and decisions", "value": "August–September 2027", "status": "provisional"},
            {"item": "Final manuscripts", "value": "October 2027; EDAS currently displays 15 October 2027", "status": "needs_administrator_confirmation"},
            {"item": "Conference dates", "value": "Website: mid-November 2027 tentative; EDAS currently displays 15–17 November 2027", "status": "needs_administrator_confirmation"},
        ],
    }


@router.get("/users")
def list_users(user: User = Depends(require_permission("users")), db: Session = Depends(get_db)):
    return {"users": [user_admin(u) for u in db.query(User).order_by(User.id).all()]}


@router.post("/users")
def create_user(
    payload: UserIn,
    request: Request,
    user: User = Depends(require_permission("users")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    if payload.role not in {"admin", "organizer", "scientific_chair", "reviewer", "author", "publisher"}:
        raise HTTPException(status_code=400, detail="Unknown role")
    if len(payload.password) < 10:
        raise HTTPException(status_code=400, detail="Password must be at least 10 characters")
    email = payload.email.lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    row = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        orcid=payload.orcid,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user.email, "user_create", email)
    return user_admin(row)


@router.patch("/users/{user_id}")
def patch_user(
    user_id: int,
    payload: UserPatch,
    request: Request,
    user: User = Depends(require_permission("users")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(User, user_id)
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.full_name is not None:
        row.full_name = payload.full_name
    if payload.role is not None:
        row.role = payload.role
    if payload.is_active is not None:
        row.is_active = payload.is_active
    if payload.orcid is not None:
        row.orcid = payload.orcid
    if payload.password:
        row.password_hash = hash_password(payload.password)
    db.commit()
    audit(db, user.email, "user_update", row.email)
    return user_admin(row)


@router.get("/content")
def list_content(user: User = Depends(require_permission("cms")), db: Session = Depends(get_db)):
    ensure_site_content(db)
    return {"blocks": [content_dict(b) for b in db.query(ContentBlock).order_by(ContentBlock.key, ContentBlock.lang)]}


@router.post("/content")
def upsert_content(
    payload: ContentIn,
    request: Request,
    user: User = Depends(require_permission("cms")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    if payload.lang not in {"en", "ar"}:
        raise HTTPException(status_code=400, detail="lang must be en or ar")
    row = db.query(ContentBlock).filter_by(key=payload.key, lang=payload.lang).first()
    if not row:
        row = ContentBlock(key=payload.key, lang=payload.lang)
        db.add(row)
    row.title = payload.title
    row.body = payload.body
    row.published = payload.published
    db.commit()
    db.refresh(row)
    audit(db, user.email, "cms_upsert", f"{payload.key}:{payload.lang}")
    return content_dict(row)


@router.get("/committees")
def list_committees(
    committee_type: str | None = None,
    user: User = Depends(require_permission("committees")),
    db: Session = Depends(get_db),
):
    q = db.query(CommitteeMember)
    if committee_type:
        q = q.filter_by(committee_type=committee_type)
    rows = q.all()
    rows.sort(
        key=lambda m: (
            0 if m.committee_type == "organizing" else 1,
            0 if (m.participation_role or "") == "advisory" else 1,
            -(m.h_index or -1),
            -(m.citations or -1),
            -(m.scopus_documents or -1),
            m.sort_order,
            m.id,
        )
    )
    return {"members": [committee_dict(m) for m in rows]}


@router.post("/committees")
def create_committee(
    payload: CommitteeIn,
    request: Request,
    user: User = Depends(require_permission("committees")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    if payload.committee_type not in {"scientific", "organizing"}:
        raise HTTPException(status_code=400, detail="committee_type must be scientific or organizing")
    row = None
    if payload.orcid:
        row = (
            db.query(CommitteeMember)
            .filter_by(committee_type=payload.committee_type, orcid=payload.orcid)
            .first()
        )
    if not row:
        row = (
            db.query(CommitteeMember)
            .filter_by(committee_type=payload.committee_type, name_en=payload.name_en)
            .first()
        )
    created = row is None
    if not row:
        row = CommitteeMember(**payload.model_dump())
        db.add(row)
    else:
        for key, value in payload.model_dump().items():
            setattr(row, key, value)
    db.commit()
    db.refresh(row)
    audit(db, user.email, "committee_create" if created else "committee_update", row.name_en)
    result = committee_dict(row)
    result["duplicate_prevented"] = not created
    return result


@router.put("/committees/{member_id}")
def update_committee(
    member_id: int,
    payload: CommitteeIn,
    request: Request,
    user: User = Depends(require_permission("committees")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(CommitteeMember, member_id)
    if not row:
        raise HTTPException(status_code=404, detail="Member not found")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.commit()
    audit(db, user.email, "committee_update", row.name_en)
    return committee_dict(row)


@router.delete("/committees/{member_id}")
def delete_committee(
    member_id: int,
    request: Request,
    user: User = Depends(require_permission("committees")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(CommitteeMember, member_id)
    if not row:
        raise HTTPException(status_code=404, detail="Member not found")
    db.delete(row)
    db.commit()
    audit(db, user.email, "committee_delete", str(member_id))
    return {"ok": True}


@router.get("/publishers")
def list_publishers(user: User = Depends(require_permission("publishers")), db: Session = Depends(get_db)):
    return {"publishers": [publisher_dict(p) for p in db.query(Publisher).order_by(Publisher.id)]}


@router.post("/publishers")
def create_publisher(
    payload: PublisherIn,
    request: Request,
    user: User = Depends(require_permission("publishers")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = Publisher(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user.email, "publisher_create", row.name)
    return publisher_dict(row)


@router.put("/publishers/{publisher_id}")
def update_publisher(
    publisher_id: int,
    payload: PublisherIn,
    request: Request,
    user: User = Depends(require_permission("publishers")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Publisher, publisher_id)
    if not row:
        raise HTTPException(status_code=404, detail="Publisher not found")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.commit()
    audit(db, user.email, "publisher_update", row.name)
    return publisher_dict(row)


@router.get("/audit")
def list_audit(user: User = Depends(require_permission("admin")), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(200).all()
    return {
        "logs": [
            {
                "id": r.id,
                "actor_email": r.actor_email,
                "action": r.action,
                "detail": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }
