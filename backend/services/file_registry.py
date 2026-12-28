from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.services.conference_paths import conference_root

SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    "venv-before-relocation",
}
RELEVANT_EXT = {
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".xlsm",
    ".pdf",
    ".csv",
    ".html",
    ".json",
    ".txt",
    ".md",
    ".db",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def registry_path() -> Path:
    return get_settings().data_dir / "file_registry.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _role_for(path: Path) -> str:
    text = str(path).replace("/", "\\")
    name = path.name
    if "سجل الموافقين" in name:
        return "committee_register"
    if "Official-Letters" in name or "نماذج" in name:
        return "correspondence_template"
    if "دعوة" in name or "دعوات" in name:
        return "invitation_draft"
    if "شكر" in name:
        return "thank_you_draft"
    if "02_اللجان" in text:
        return "committee"
    if "03_المراسلات" in text:
        return "correspondence"
    if "04_الناشرون" in text or "مراسلات الناشرين" in text:
        return "publisher"
    if "05_EDAS" in text:
        return "edas"
    if "10_الإعلام" in text:
        return "website"
    if name.endswith(".db"):
        return "database"
    if "99_" in text:
        return "archive_or_backup"
    return "conference_file"


def scan_registry() -> dict:
    root = conference_root()
    files = []
    hashes: dict[str, list[str]] = defaultdict(list)
    folders = set()
    if root.exists():
        for dirpath, dirnames, filenames in os.walk(root):
            current = Path(dirpath)
            dirnames[:] = [name for name in dirnames if name not in SKIP_DIR_NAMES]
            folders.add(str(current))
            if current.name == "ICFCMA-2027" or "ICFCMA-2027" in current.parts:
                # Keep application code out of the private document registry, except public website copies.
                if current.name != "10_الإعلام_والموقع" and "10_الإعلام_والموقع" not in current.parts:
                    dirnames[:] = []
                    continue
            for name in filenames:
                path = current / name
                if path.suffix.lower() not in RELEVANT_EXT:
                    continue
                try:
                    digest = _sha256(path)
                    stat = path.stat()
                except OSError:
                    continue
                rec = {
                    "path": str(path),
                    "name": name,
                    "role": _role_for(path),
                    "sha256": digest,
                    "size": stat.st_size,
                    "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    "archived": any(part.startswith("99_") for part in path.parts),
                    "sync_status": "inventoried",
                }
                files.append(rec)
                hashes[digest].append(str(path))
    duplicates = [
        {"sha256": digest, "count": len(paths), "paths": paths}
        for digest, paths in hashes.items()
        if len(paths) > 1
    ]
    payload = {
        "generated_at": utcnow().isoformat(),
        "conference_root": str(root),
        "folder_count": len(folders),
        "file_count": len(files),
        "duplicate_groups": len(duplicates),
        "files": files,
        "duplicates": duplicates,
    }
    registry_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_registry() -> dict:
    path = registry_path()
    if not path.exists():
        return scan_registry()
    return json.loads(path.read_text(encoding="utf-8"))
