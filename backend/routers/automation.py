from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.db import get_db
from backend.models import User
from backend.security import require_csrf, require_permission
from backend.services.approvals import create_approval
from backend.services.automation import (
    authorize_external_actions,
    control_center_state,
    run_dict,
    run_now,
    update_workflow,
    workflow_dict,
)

router = APIRouter(prefix="/api/admin/automation", tags=["automation"])


class WorkflowPatch(BaseModel):
    enabled: bool | None = None
    mode: str | None = None
    interval_minutes: int | None = None


class AuthorizationIn(BaseModel):
    authorized: bool
    confirm: bool = False


@router.get("")
def automation_home(user: User = Depends(require_permission("automation")), db: Session = Depends(get_db)):
    return control_center_state(db)


@router.patch("/workflows/{key}")
def patch_workflow(
    key: str,
    payload: WorkflowPatch,
    request: Request,
    user: User = Depends(require_permission("automation")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        row = update_workflow(db, key, payload.model_dump(exclude_none=True), user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return workflow_dict(row)


@router.post("/workflows/{key}/run")
def run_workflow(
    key: str,
    request: Request,
    user: User = Depends(require_permission("automation")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        run = run_now(db, key, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return run_dict(run)


@router.post("/external-actions")
def set_external_actions(
    payload: AuthorizationIn,
    request: Request,
    user: User = Depends(require_permission("automation")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    if payload.authorized and not payload.confirm:
        raise HTTPException(status_code=400, detail="Administrator confirmation is required")
    return authorize_external_actions(db, user.email, payload.authorized)


@router.post("/workflows/{key}/request-approval")
def request_workflow_approval(
    key: str,
    payload: WorkflowPatch,
    request: Request,
    user: User = Depends(require_permission("automation")),
    db: Session = Depends(get_db),
):
    require_csrf(request)
    row = create_approval(db, "automation_workflow", {"key": key, **payload.model_dump(exclude_none=True)}, user.email)
    return {"approval_id": row.id, "status": row.status}
