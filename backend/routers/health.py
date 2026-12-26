from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.db import get_db
from backend.models import ApprovalRequest, CommitteeMember
from backend.services.gmail import gmail_configured

router = APIRouter(tags=["health"])


@router.get("/api/mcp/health")
def mcp_health(db: Session = Depends(get_db)):
    settings = get_settings()
    return {
        "ok": True,
        "service": "ICFCMA-2027-MCP",
        "transport": "streamable-http",
        "endpoint": "/mcp",
        "auth": "oauth2.1-bearer",
        "resource": settings.icfcma_mcp_resource_url,
        "database": "ok",
        "committee_members": db.query(CommitteeMember).count(),
        "pending_approvals": db.query(ApprovalRequest).filter_by(status="pending").count(),
        "gmail_configured": gmail_configured(),
        "https_required_for_chatgpt_remote": True,
        "public_deployment": bool(settings.icfcma_public_deployment),
        "public_mcp_endpoint": settings.icfcma_mcp_resource_url if settings.icfcma_public_deployment else None,
    }
