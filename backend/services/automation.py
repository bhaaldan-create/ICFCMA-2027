from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.audit import audit
from backend.config import get_settings
from backend.db import get_session_factory
from backend.models import (
    AutomationRun,
    AutomationSetting,
    AutomationTask,
    AutomationWorkflow,
    CommitteeMember,
    ContentBlock,
    Correspondence,
    EmailOutbox,
    Publisher,
    Review,
    Submission,
)
from backend.services.approvals import create_approval
from backend.services.backup import create_backup
from backend.services.edas import edas_status
from backend.services.gmail import gmail_configured, probe_gmail
from backend.services.ollama import ollama_status
from backend.services.scholarly import lookup_crossref, lookup_orcid

WORKFLOWS = [
    {
        "key": "email_committees",
        "name_en": "Email and Committees",
        "name_ar": "البريد واللجان",
        "mode": "approval",
        "interval_minutes": 0,
    },
    {
        "key": "manuscripts_review",
        "name_en": "Manuscripts and Peer Review",
        "name_ar": "البحوث والتحكيم",
        "mode": "approval",
        "interval_minutes": 0,
    },
    {
        "key": "publishers",
        "name_en": "Publishers",
        "name_ar": "الناشرون",
        "mode": "approval",
        "interval_minutes": 0,
    },
    {
        "key": "website_edas",
        "name_en": "Website and EDAS",
        "name_ar": "الموقع وEDAS",
        "mode": "approval",
        "interval_minutes": 0,
    },
    {
        "key": "monitoring_backups",
        "name_en": "Monitoring, Reports and Backups",
        "name_ar": "المراقبة والتقارير والنسخ الاحتياطي",
        "mode": "automatic",
        "interval_minutes": 60,
    },
]
MODES = {"automatic", "approval", "manual"}
SAFE_AUTOMATIC = {"monitoring_backups"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(AutomationSetting).filter_by(key=key).first()
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.query(AutomationSetting).filter_by(key=key).first()
    if not row:
        row = AutomationSetting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()


def external_actions_authorized(db: Session) -> bool:
    return get_setting(db, "external_actions_authorized", "false").lower() == "true"


def ensure_defaults(db: Session) -> None:
    if not db.query(AutomationSetting).filter_by(key="external_actions_authorized").first():
        db.add(AutomationSetting(key="external_actions_authorized", value="false"))
    if not db.query(AutomationSetting).filter_by(key="draft_only").first():
        db.add(AutomationSetting(key="draft_only", value="true"))
    for item in WORKFLOWS:
        row = db.query(AutomationWorkflow).filter_by(key=item["key"]).first()
        if row:
            continue
        next_run = utcnow() + timedelta(minutes=item["interval_minutes"]) if item["interval_minutes"] else None
        db.add(
            AutomationWorkflow(
                key=item["key"],
                name_en=item["name_en"],
                name_ar=item["name_ar"],
                enabled=True,
                mode=item["mode"],
                interval_minutes=item["interval_minutes"],
                next_run_at=next_run,
            )
        )
    db.commit()


def workflow_dict(row: AutomationWorkflow) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "name_en": row.name_en,
        "name_ar": row.name_ar,
        "enabled": row.enabled,
        "mode": row.mode,
        "interval_minutes": row.interval_minutes,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "last_status": row.last_status,
    }


def task_dict(row: AutomationTask) -> dict:
    return {
        "id": row.id,
        "workflow_key": row.workflow_key,
        "trigger": row.trigger,
        "status": row.status,
        "requested_by": row.requested_by,
        "error": row.error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def run_dict(row: AutomationRun) -> dict:
    return {
        "id": row.id,
        "workflow_key": row.workflow_key,
        "task_id": row.task_id,
        "trigger": row.trigger,
        "mode": row.mode,
        "status": row.status,
        "summary": row.summary,
        "result": json.loads(row.result_json or "{}"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def update_workflow(db: Session, key: str, payload: dict, actor: str) -> AutomationWorkflow:
    ensure_defaults(db)
    row = db.query(AutomationWorkflow).filter_by(key=key).first()
    if not row:
        raise ValueError("Unknown workflow")
    if "enabled" in payload:
        row.enabled = bool(payload["enabled"])
    if "mode" in payload:
        mode = str(payload["mode"])
        if mode not in MODES:
            raise ValueError("Mode must be automatic, approval, or manual")
        if mode == "automatic" and key not in SAFE_AUTOMATIC and not external_actions_authorized(db):
            raise ValueError("Automatic mode for this workflow requires administrator authorization of external actions")
        row.mode = mode
    if "interval_minutes" in payload:
        minutes = int(payload["interval_minutes"])
        if minutes < 0:
            raise ValueError("interval_minutes cannot be negative")
        row.interval_minutes = minutes
    if row.enabled and row.interval_minutes > 0:
        row.next_run_at = utcnow() + timedelta(minutes=row.interval_minutes)
    else:
        row.next_run_at = None
    db.commit()
    db.refresh(row)
    audit(db, actor, "automation_workflow_update", key)
    return row


def enqueue_task(db: Session, key: str, trigger: str, actor: str) -> AutomationTask:
    ensure_defaults(db)
    row = db.query(AutomationWorkflow).filter_by(key=key).first()
    if not row:
        raise ValueError("Unknown workflow")
    if not row.enabled:
        raise ValueError("Workflow is disabled")
    task = AutomationTask(workflow_key=key, trigger=trigger, status="pending", requested_by=actor)
    db.add(task)
    db.commit()
    db.refresh(task)
    audit(db, actor, "automation_task_queued", f"{key}:{task.id}")
    return task


def _draft_email(db: Session, subject: str, body: str) -> Correspondence:
    row = Correspondence(
        kind="automation_draft",
        to_address="draft@localhost",
        subject=subject,
        body=body,
        status="draft",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _run_email_committees(db: Session, workflow: AutomationWorkflow) -> dict:
    from backend.services.committee_acceptance import run_acceptance_workflow

    result = run_acceptance_workflow(db, "automation")
    result["gmail_configured"] = gmail_configured()
    if workflow.mode == "approval":
        approval = create_approval(
            db,
            "automation_review",
            {
                "workflow": workflow.key,
                "report_file": result.get("report_file"),
                "note": "Review verified committee acceptances. No email was sent.",
            },
            "automation",
        )
        result["approval_id"] = approval.id
    return result


def _run_manuscripts(db: Session, workflow: AutomationWorkflow) -> dict:
    submissions = db.query(Submission).count()
    pending_reviews = db.query(Review).filter(Review.status != "submitted").count()
    draft = _draft_email(
        db,
        "Draft: manuscript and review status",
        f"Submissions: {submissions}. Reviews not submitted: {pending_reviews}. Author identities are omitted.",
    )
    result = {
        "submissions": submissions,
        "reviews_open": pending_reviews,
        "draft_id": draft.id,
        "external_action": "not_taken",
    }
    if workflow.mode == "approval":
        approval = create_approval(
            db,
            "automation_review",
            {"workflow": workflow.key, "draft_id": draft.id},
            "automation",
        )
        result["approval_id"] = approval.id
    return result


def _run_publishers(db: Session, workflow: AutomationWorkflow) -> dict:
    rows = db.query(Publisher).all()
    confirmed = [row.name for row in rows if row.written_confirmation]
    unconfirmed = [row.name for row in rows if not row.written_confirmation]
    draft = _draft_email(
        db,
        "Draft: publisher status",
        "Confirmed in writing: "
        + (", ".join(confirmed) or "none")
        + ". Unconfirmed: "
        + (", ".join(unconfirmed) or "none")
        + ". Acceptance for presentation does not guarantee publication.",
    )
    result = {
        "publishers": len(rows),
        "written_confirmation": len(confirmed),
        "draft_id": draft.id,
        "external_action": "not_taken",
    }
    if workflow.mode == "approval":
        approval = create_approval(db, "automation_review", {"workflow": workflow.key, "draft_id": draft.id}, "automation")
        result["approval_id"] = approval.id
    return result


def _run_website_edas(db: Session, workflow: AutomationWorkflow) -> dict:
    blocks = db.query(ContentBlock).count()
    edas = edas_status(db)
    draft = _draft_email(
        db,
        "Draft: website and EDAS status",
        f"Content blocks: {blocks}. EDAS status: {edas.get('status')}. Public API: false.",
    )
    result = {
        "content_blocks": blocks,
        "edas": {"status": edas.get("status"), "public_api": False},
        "draft_id": draft.id,
        "external_action": "not_taken",
    }
    if workflow.mode == "approval":
        approval = create_approval(db, "automation_review", {"workflow": workflow.key, "draft_id": draft.id}, "automation")
        result["approval_id"] = approval.id
    return result


def _run_monitoring(db: Session, workflow: AutomationWorkflow) -> dict:
    settings = get_settings()
    report = {
        "gmail": probe_gmail(db),
        "edas": edas_status(db),
        "scopus": {"configured": bool(settings.scopus_api_key), "status": "configured" if settings.scopus_api_key else "unconfigured"},
        "orcid": lookup_orcid("0000-0002-2995-5308", db),
        "crossref": lookup_crossref("10.1038/nphys1170", db),
        "ollama": ollama_status(db),
        "external_actions_authorized": external_actions_authorized(db),
        "draft_only": get_setting(db, "draft_only", "true") == "true",
    }
    backup = create_backup(db, "automation")
    report_dir = settings.data_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    path = report_dir / f"automation-monitor-{stamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "report_file": path.name,
        "backup": backup.filename,
        "gmail": report["gmail"].get("status"),
        "edas": report["edas"].get("status"),
        "scopus": report["scopus"].get("status"),
        "orcid": report["orcid"].get("status"),
        "crossref": report["crossref"].get("status"),
        "ollama": report["ollama"].get("status"),
        "external_action": "local_backup_and_report_only",
    }


RUNNERS = {
    "email_committees": _run_email_committees,
    "manuscripts_review": _run_manuscripts,
    "publishers": _run_publishers,
    "website_edas": _run_website_edas,
    "monitoring_backups": _run_monitoring,
}


def execute_task(db: Session, task: AutomationTask) -> AutomationRun:
    workflow = db.query(AutomationWorkflow).filter_by(key=task.workflow_key).first()
    if not workflow:
        raise ValueError("Unknown workflow")
    task.status = "running"
    task.started_at = utcnow()
    db.commit()
    try:
        if workflow.mode == "manual" and task.trigger == "schedule":
            result = {"skipped": True, "reason": "manual_mode"}
            status = "skipped"
            summary = "Scheduled run skipped because the workflow is in manual mode."
        else:
            result = RUNNERS[workflow.key](db, workflow)
            status = "ok"
            summary = f"{workflow.name_en} completed in {workflow.mode} mode."
        task.status = "done" if status == "ok" else status
        task.result_json = json.dumps(result, ensure_ascii=False)
        task.finished_at = utcnow()
        workflow.last_run_at = utcnow()
        workflow.last_status = status
        if workflow.enabled and workflow.interval_minutes > 0:
            workflow.next_run_at = utcnow() + timedelta(minutes=workflow.interval_minutes)
        run = AutomationRun(
            workflow_key=workflow.key,
            task_id=task.id,
            trigger=task.trigger,
            mode=workflow.mode,
            status=status,
            summary=summary,
            result_json=json.dumps(result, ensure_ascii=False),
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        audit(db, task.requested_by or "automation", "automation_run", f"{workflow.key}:{status}")
        return run
    except Exception as exc:  # noqa: BLE001
        task.status = "failed"
        task.error = str(exc)
        task.finished_at = utcnow()
        workflow.last_status = "failed"
        run = AutomationRun(
            workflow_key=workflow.key,
            task_id=task.id,
            trigger=task.trigger,
            mode=workflow.mode,
            status="failed",
            summary=str(exc),
            result_json="{}",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        audit(db, task.requested_by or "automation", "automation_run_failed", workflow.key)
        return run


def process_queue(db: Session, limit: int = 10) -> list[AutomationRun]:
    ensure_defaults(db)
    tasks = (
        db.query(AutomationTask)
        .filter_by(status="pending")
        .order_by(AutomationTask.id.asc())
        .limit(limit)
        .all()
    )
    return [execute_task(db, task) for task in tasks]


def enqueue_due_workflows(db: Session) -> int:
    ensure_defaults(db)
    now = utcnow()
    queued = 0
    for row in db.query(AutomationWorkflow).filter_by(enabled=True).all():
        if row.interval_minutes <= 0:
            continue
        due = _aware(row.next_run_at)
        if due and due > now:
            continue
        pending = (
            db.query(AutomationTask)
            .filter_by(workflow_key=row.key, status="pending")
            .first()
        )
        if pending:
            continue
        enqueue_task(db, row.key, "schedule", "scheduler")
        queued += 1
    return queued


def tick() -> dict:
    db = get_session_factory()()
    try:
        queued = enqueue_due_workflows(db)
        runs = process_queue(db)
        return {"queued": queued, "processed": len(runs)}
    finally:
        db.close()


def run_now(db: Session, key: str, actor: str) -> AutomationRun:
    task = enqueue_task(db, key, "manual", actor)
    return execute_task(db, task)


def authorize_external_actions(db: Session, actor: str, authorized: bool) -> dict:
    set_setting(db, "external_actions_authorized", "true" if authorized else "false")
    if not authorized:
        set_setting(db, "draft_only", "true")
    audit(db, actor, "automation_external_authorization", "true" if authorized else "false")
    return {
        "external_actions_authorized": authorized,
        "draft_only": get_setting(db, "draft_only", "true") == "true",
    }


def last_correspondence_test() -> dict | None:
    path = get_settings().data_dir / "reports" / "last-correspondence-test.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def control_center_state(db: Session) -> dict:
    ensure_defaults(db)
    return {
        "external_actions_authorized": external_actions_authorized(db),
        "draft_only": get_setting(db, "draft_only", "true") == "true",
        "scheduler": "disabled" if os.environ.get("ICFCMA_DISABLE_SCHEDULER") == "1" else "enabled",
        "workflows": [workflow_dict(row) for row in db.query(AutomationWorkflow).order_by(AutomationWorkflow.id).all()],
        "queue": [task_dict(row) for row in db.query(AutomationTask).order_by(AutomationTask.id.desc()).limit(50).all()],
        "history": [run_dict(row) for row in db.query(AutomationRun).order_by(AutomationRun.id.desc()).limit(50).all()],
        "last_correspondence_test": last_correspondence_test(),
    }


async def scheduler_loop(stop: asyncio.Event) -> None:
    from backend.services.gmail_monitor import monitor_tick

    while not stop.is_set():
        # Mail checks stay independent from slower backup/monitoring workflows.
        try:
            await asyncio.to_thread(monitor_tick)
        except Exception:
            pass
        try:
            await asyncio.to_thread(tick)
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except asyncio.TimeoutError:
            continue
