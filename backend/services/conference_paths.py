from __future__ import annotations

import os
from pathlib import Path

from backend.config import ROOT

REGISTER_NAME = "سجل الموافقين - اللجنة العلمية ICFCMA 2027.xlsx"
COMMITTEE_DIR = "02_اللجان_العلمية"


def conference_root() -> Path:
    env = os.environ.get("ICFCMA_CONFERENCE_ROOT", "").strip()
    if env:
        return Path(env)
    candidates = [
        ROOT.parent,
        ROOT.parent / "مؤتمر",
        Path.home() / "Desktop" / "مؤتمر",
    ]
    for path in candidates:
        if (path / COMMITTEE_DIR).exists():
            return path
    return ROOT.parent


def register_path() -> Path | None:
    path = conference_root() / COMMITTEE_DIR / REGISTER_NAME
    return path if path.exists() else None


def reports_dir() -> Path:
    path = conference_root() / "11_التقارير"
    path.mkdir(parents=True, exist_ok=True)
    return path
