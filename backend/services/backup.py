from __future__ import annotations

import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import BackupRecord


def create_backup(db: Session, created_by: str) -> BackupRecord:
    settings = get_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"icfcma-backup-{stamp}.zip"
    target = settings.backup_dir / filename
    db.commit()
    db.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
    db.commit()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if settings.db_path.exists():
            zf.write(settings.db_path, arcname="icfcma.db")
        uploads = settings.upload_dir
        if uploads.exists():
            for path in uploads.rglob("*"):
                if path.is_file():
                    zf.write(path, arcname=str(Path("uploads") / path.relative_to(uploads)))
    record = BackupRecord(filename=filename, size_bytes=target.stat().st_size, created_by=created_by)
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def restore_backup(db: Session, filename: str) -> dict:
    settings = get_settings()
    source = settings.backup_dir / filename
    if not source.exists() or source.suffix != ".zip":
        raise FileNotFoundError("Backup archive not found")
    restore_dir = settings.data_dir / "restore-tmp"
    if restore_dir.exists():
        shutil.rmtree(restore_dir)
    restore_dir.mkdir(parents=True)
    with zipfile.ZipFile(source, "r") as zf:
        zf.extractall(restore_dir)
    db_file = restore_dir / "icfcma.db"
    if not db_file.exists():
        raise FileNotFoundError("Backup does not contain icfcma.db")
    db.close()
    shutil.copy2(db_file, settings.db_path)
    uploads_src = restore_dir / "uploads"
    if uploads_src.exists():
        if settings.upload_dir.exists():
            shutil.rmtree(settings.upload_dir)
        shutil.copytree(uploads_src, settings.upload_dir)
    shutil.rmtree(restore_dir)
    return {"restored": filename, "status": "ok"}
