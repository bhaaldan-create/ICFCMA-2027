from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import get_settings, reset_settings_cache  # noqa: E402
from backend.db import Base, get_engine, get_session_factory, reset_engine  # noqa: E402
from backend.migrate import ensure_schema  # noqa: E402
from backend import models as _models  # noqa: E402,F401
from backend.models import CommitteeMember, User  # noqa: E402
from backend.seed import seed_if_needed  # noqa: E402


def _session():
    reset_settings_cache()
    reset_engine()
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = get_engine()
    Base.metadata.create_all(engine)
    ensure_schema(engine)
    db = get_session_factory()()
    seed_if_needed(db)
    return db


def cmd_migrate() -> dict:
    db = _session()
    try:
        settings = get_settings()
        return {
            "ok": True,
            "database": str(settings.db_path),
            "users": db.query(User).count(),
            "committee_members": db.query(CommitteeMember).count(),
        }
    finally:
        db.close()


def cmd_integrations() -> dict:
    db = _session()
    try:
        from backend.config import get_settings
        from backend.services.edas import edas_status
        from backend.services.gmail import gmail_configured, probe_gmail
        from backend.services.ollama import ollama_status
        from backend.services.scholarly import lookup_crossref, lookup_orcid, lookup_scopus

        settings = get_settings()
        gmail = probe_gmail(db)
        edas = edas_status(db)
        if settings.scopus_api_key.strip():
            scopus = lookup_scopus("ICFCMA", db)
            scopus_status = scopus.get("status") or ("ok" if scopus.get("ok") else "error")
        else:
            scopus = {"ok": False, "status": "unconfigured", "configured": False}
            scopus_status = "unconfigured"
        orcid = lookup_orcid("0000-0002-2995-5308", db)
        crossref = lookup_crossref("10.1038/nphys1170", db)
        ollama = ollama_status(db)
        return {
            "gmail": {
                "status": gmail.get("status", "error"),
                "configured": gmail_configured(),
                "detail": gmail.get("detail", ""),
            },
            "edas": {
                "status": edas.get("status", "unconfigured"),
                "configured": bool(edas.get("configured")),
                "public_api": False,
                "detail": edas.get("detail", ""),
            },
            "scopus": {
                "status": scopus_status,
                "configured": bool(settings.scopus_api_key.strip()),
                "detail": scopus.get("detail", ""),
            },
            "orcid": {
                "status": orcid.get("status", "error"),
                "ok": bool(orcid.get("ok")),
                "mode": "public_api",
            },
            "crossref": {
                "status": crossref.get("status", "error"),
                "ok": bool(crossref.get("ok")),
                "mode": "public_api",
            },
            "ollama": {
                "status": ollama.get("status", "unavailable"),
                "ok": bool(ollama.get("ok")),
                "model_available": bool(ollama.get("model_available")),
                "configured_model": ollama.get("configured_model") or settings.ollama_model,
            },
        }
    finally:
        db.close()


def cmd_backup() -> dict:
    db = _session()
    try:
        from backend.services.backup import create_backup

        record = create_backup(db, "windows-launcher")
        return {
            "ok": True,
            "filename": record.filename,
            "size_bytes": record.size_bytes,
        }
    finally:
        db.close()


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in {"migrate", "integrations", "backup"}:
        print(json.dumps({"ok": False, "detail": "usage: migrate|integrations|backup"}))
        return 2
    command = argv[1]
    try:
        if command == "migrate":
            payload = cmd_migrate()
        elif command == "integrations":
            payload = cmd_integrations()
        else:
            payload = cmd_backup()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "detail": str(exc)}))
        return 1
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
