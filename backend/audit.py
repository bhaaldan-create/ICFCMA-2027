from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models import AuditLog


def audit(db: Session, actor_email: str, action: str, detail: str = "") -> None:
    db.add(AuditLog(actor_email=actor_email, action=action, detail=detail[:4000]))
    db.commit()
