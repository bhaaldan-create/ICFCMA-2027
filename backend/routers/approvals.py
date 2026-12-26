from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import ApprovalRequest, Correspondence, User
from backend.security import require_csrf, require_permission
from backend.services.approvals import approval_dict, approve_approval, correspondence_dict, reject_approval

router = APIRouter(prefix="/api/admin", tags=["approvals"])


class DecisionIn(BaseModel):
    note: str = ""


@router.get("/approvals")
def list_approvals(user: User = Depends(require_permission("approvals")), db: Session = Depends(get_db)):
    rows = db.query(ApprovalRequest).order_by(ApprovalRequest.id.desc()).limit(200).all()
    return {"approvals": [approval_dict(r) for r in rows]}


@router.post("/approvals/{approval_id}/approve")
def approve(
    approval_id: int,
    payload: DecisionIn,
    request: Request,
    user: User = Depends(require_permission("approvals")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(ApprovalRequest, approval_id)
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    try:
        row = approve_approval(db, row, user.email, payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return approval_dict(row)


@router.post("/approvals/{approval_id}/reject")
def reject(
    approval_id: int,
    payload: DecisionIn,
    request: Request,
    user: User = Depends(require_permission("approvals")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = db.get(ApprovalRequest, approval_id)
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    try:
        row = reject_approval(db, row, user.email, payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return approval_dict(row)


@router.get("/correspondence")
def list_correspondence(user: User = Depends(require_permission("email")), db: Session = Depends(get_db)):
    rows = db.query(Correspondence).order_by(Correspondence.id.desc()).limit(200).all()
    return {"messages": [correspondence_dict(r) for r in rows]}
