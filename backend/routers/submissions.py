from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.db import get_db
from backend.models import Review, Submission, SubmissionAuthor, User
from backend.security import get_current_user, permissions_for, require_csrf, require_permission
from backend.serialize import integrity_dict, review_dict, submission_dict
from backend.services.extract import extract_text
from backend.services.plagiarism import screen_submission
from backend.services.scholarly import lookup_orcid, search_crossref_title

router = APIRouter(tags=["submissions"])

ALLOWED = {".pdf", ".docx", ".txt"}


class AuthorIn(BaseModel):
    full_name: str
    email: str = ""
    affiliation: str = ""
    orcid: str = ""
    is_corresponding: bool = False


class SubmissionIn(BaseModel):
    title: str
    abstract: str = ""
    keywords: str = ""
    track: str = ""
    language: str = "en"
    funding: str = ""
    conflicts: str = ""
    ai_disclosure: str = ""
    authors: list[AuthorIn] = []


class ReviewIn(BaseModel):
    originality: int
    methodology: int
    relevance: int
    clarity: int
    ethics: int
    recommendation: str
    comments_authors: str = ""
    comments_chairs: str = ""


class AssignIn(BaseModel):
    submission_id: int
    reviewer_id: int


class DecisionIn(BaseModel):
    status: str
    decision_note: str = ""


def _code() -> str:
    return "ICF-" + secrets.token_hex(3).upper()


def _can_manage(user: User) -> bool:
    perms = permissions_for(user.role)
    return user.role == "admin" or "submissions" in perms or "reviews" in perms


@router.post("/api/submissions")
def create_submission(
    payload: SubmissionIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    abstract = (payload.abstract or "").strip()
    words = len(abstract.split())
    if not abstract or words < 200 or words > 300:
        raise HTTPException(status_code=400, detail="Abstract must be 200-300 words")
    row = Submission(
        code=_code(),
        title=payload.title,
        abstract=abstract,
        keywords=payload.keywords,
        track=payload.track,
        language=payload.language,
        status="draft",
        submitter_id=user.id,
        funding=payload.funding,
        conflicts=payload.conflicts,
        ai_disclosure=payload.ai_disclosure,
    )
    db.add(row)
    db.flush()
    for author in payload.authors:
        db.add(SubmissionAuthor(submission_id=row.id, **author.model_dump()))
    db.commit()
    db.refresh(row)
    audit(db, user.email, "submission_create", row.code)
    return submission_dict(row)


@router.get("/api/submissions")
def list_submissions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Submission)
    if not _can_manage(user) and user.role != "reviewer":
        q = q.filter_by(submitter_id=user.id)
    elif user.role == "reviewer":
        assigned_ids = [r.submission_id for r in db.query(Review).filter_by(reviewer_id=user.id)]
        q = q.filter(Submission.id.in_(assigned_ids or [-1]))
    rows = q.order_by(Submission.id.desc()).all()
    hide = user.role == "reviewer"
    return {"submissions": [submission_dict(r, hide_authors=hide) for r in rows]}


@router.get("/api/submissions/{submission_id}")
def get_submission(submission_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Submission, submission_id)
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    if user.role == "reviewer":
        assigned = db.query(Review).filter_by(submission_id=row.id, reviewer_id=user.id).first()
        if not assigned:
            raise HTTPException(status_code=403, detail="Permission denied")
        return submission_dict(row, hide_authors=True)
    if row.submitter_id != user.id and not _can_manage(user):
        raise HTTPException(status_code=403, detail="Permission denied")
    return submission_dict(row)


@router.post("/api/submissions/{submission_id}/files")
async def upload_manuscript(
    submission_id: int,
    request: Request,
    manuscript: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Submission, submission_id)
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    if row.submitter_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Permission denied")
    suffix = Path(manuscript.filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(status_code=400, detail="Allowed files: PDF, DOCX, TXT")
    settings = get_settings()
    dest = settings.upload_dir / f"{row.code}-manuscript{suffix}"
    data = await manuscript.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large")
    dest.write_bytes(data)
    row.manuscript_path = str(dest)
    row.extracted_text = extract_text(dest)
    db.commit()
    audit(db, user.email, "manuscript_upload", row.code)
    return {"ok": True, "extracted_chars": len(row.extracted_text)}


@router.post("/api/submissions/{submission_id}/submit")
def finalize_submission(
    submission_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Submission, submission_id)
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    if row.submitter_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Permission denied")
    if not row.manuscript_path:
        raise HTTPException(status_code=400, detail="Upload a manuscript first")
    row.status = "submitted"
    db.commit()
    report = screen_submission(db, row)
    audit(db, user.email, "submission_submit", row.code)
    return {"submission": submission_dict(row), "integrity": integrity_dict(report)}


@router.post("/api/submissions/{submission_id}/screen")
def run_screen(
    submission_id: int,
    request: Request,
    user: User = Depends(require_permission("integrity")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Submission, submission_id)
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    report = screen_submission(db, row)
    crossref = search_crossref_title(row.title, db)
    orcid_checks = []
    for author in row.authors:
        if author.orcid:
            orcid_checks.append(lookup_orcid(author.orcid, db))
    audit(db, user.email, "integrity_screen", row.code)
    return {
        "local": integrity_dict(report),
        "crossref_title_search": crossref,
        "orcid_checks": orcid_checks,
        "note": "Local similarity is computed from stored manuscripts. Crossref and ORCID results are live API responses when the network call succeeds.",
    }


@router.post("/api/reviews/assign")
def assign_review(
    payload: AssignIn,
    request: Request,
    user: User = Depends(require_permission("reviews")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    submission = db.get(Submission, payload.submission_id)
    reviewer = db.get(User, payload.reviewer_id)
    if not submission or not reviewer:
        raise HTTPException(status_code=404, detail="Submission or reviewer not found")
    if reviewer.role not in {"reviewer", "scientific_chair", "admin"}:
        raise HTTPException(status_code=400, detail="User is not a reviewer")
    existing = db.query(Review).filter_by(submission_id=submission.id, reviewer_id=reviewer.id).first()
    if existing:
        return review_dict(existing)
    row = Review(submission_id=submission.id, reviewer_id=reviewer.id, status="assigned")
    submission.status = "under_review"
    db.add(row)
    db.commit()
    db.refresh(row)
    audit(db, user.email, "review_assign", f"{submission.code}->{reviewer.email}")
    return review_dict(row)


@router.get("/api/reviews/mine")
def my_reviews(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Review).filter_by(reviewer_id=user.id).all()
    return {"reviews": [review_dict(r) for r in rows]}


@router.post("/api/reviews/{review_id}")
def submit_review(
    review_id: int,
    payload: ReviewIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Review, review_id)
    if not row:
        raise HTTPException(status_code=404, detail="Review not found")
    if row.reviewer_id != user.id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Permission denied")
    for field in ["originality", "methodology", "relevance", "clarity", "ethics"]:
        value = getattr(payload, field)
        if value < 1 or value > 5:
            raise HTTPException(status_code=400, detail=f"{field} must be 1-5")
        setattr(row, field, value)
    row.recommendation = payload.recommendation
    row.comments_authors = payload.comments_authors
    row.comments_chairs = payload.comments_chairs
    row.status = "submitted"
    row.submitted_at = datetime.now(timezone.utc)
    db.commit()
    audit(db, user.email, "review_submit", str(review_id))
    return review_dict(row)


@router.post("/api/submissions/{submission_id}/decision")
def decide(
    submission_id: int,
    payload: DecisionIn,
    request: Request,
    user: User = Depends(require_permission("reviews")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(Submission, submission_id)
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    if payload.status not in {"accepted", "rejected", "minor_revision", "major_revision"}:
        raise HTTPException(status_code=400, detail="Invalid decision")
    row.status = payload.status
    row.decision_note = payload.decision_note
    db.commit()
    audit(db, user.email, "decision", f"{row.code}:{payload.status}")
    return submission_dict(row)


@router.get("/api/admin/reviews")
def all_reviews(user: User = Depends(require_permission("reviews")), db: Session = Depends(get_db)):
    return {"reviews": [review_dict(r) for r in db.query(Review).order_by(Review.id.desc()).all()]}
