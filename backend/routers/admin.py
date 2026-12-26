from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.db import get_db
from backend.models import AuditLog, CommitteeMember, ContentBlock, Publisher, User
from backend.security import hash_password, require_csrf, require_permission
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


class PublisherIn(BaseModel):
    name: str
    contact_email: str = ""
    website: str = ""
    status: str = "prospect"
    notes: str = ""
    written_confirmation: bool = False


@router.get("/dashboard")
def dashboard(user: User = Depends(require_permission("admin")), db: Session = Depends(get_db)):
    from backend.models import IntegrityReport, Review, Submission

    return {
        "users": db.query(User).count(),
        "submissions": db.query(Submission).count(),
        "reviews": db.query(Review).count(),
        "integrity_reports": db.query(IntegrityReport).count(),
        "committee_members": db.query(CommitteeMember).count(),
        "publishers": db.query(Publisher).count(),
        "content_blocks": db.query(ContentBlock).count(),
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
    return {"members": [committee_dict(m) for m in q.order_by(CommitteeMember.sort_order, CommitteeMember.id)]}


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
    row = CommitteeMember(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user.email, "committee_create", row.name_en)
    return committee_dict(row)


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
