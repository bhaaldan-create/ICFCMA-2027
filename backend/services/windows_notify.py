from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from backend.config import ROOT, get_settings

GENERIC_TITLE = "ICFCMA 2027"
GENERIC_BODY = "وصلت رسالة مؤتمر جديدة وتحتاج إلى مراجعة المسؤول."
APP_ID = "ICFCMA.2027.Conference"


def settings_path() -> Path:
    return get_settings().data_dir / "notify-settings.json"


def load_notify_settings() -> dict:
    path = settings_path()
    if not path.exists():
        return {"windows_enabled": True, "play_sound": False}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"windows_enabled": True, "play_sound": False}
    return {
        "windows_enabled": bool(payload.get("windows_enabled", True)),
        "play_sound": bool(payload.get("play_sound", False)),
    }


def save_notify_settings(windows_enabled: bool = True, play_sound: bool = False) -> dict:
    payload = {"windows_enabled": bool(windows_enabled), "play_sound": bool(play_sound)}
    settings_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def notify_windows(enabled: bool = True, play_sound: bool | None = None, launch_url: str = "") -> dict:
    settings = load_notify_settings()
    if not enabled or not settings.get("windows_enabled", True):
        return {"ok": False, "status": "disabled", "detail": "Windows notifications are disabled."}
    if sys.platform != "win32":
        return {"ok": False, "status": "unavailable", "detail": "Windows notifications require Windows."}
    sound = settings.get("play_sound", False) if play_sound is None else bool(play_sound)
    launch = launch_url or "http://127.0.0.1:8080/admin?view=inbox&lang=ar"
    script = ROOT / "scripts" / "icfcma-toast.ps1"
    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-AppId",
        APP_ID,
        "-LaunchUrl",
        launch,
    ]
    if sound:
        command.append("-PlaySound")
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        stdout = completed.stdout or ""
        if completed.returncode != 0 or "toast-shown" not in stdout:
            return {
                "ok": False,
                "status": "error",
                "detail": (completed.stderr or stdout or "toast failed")[:400],
            }
        history_count = 0
        for line in stdout.splitlines():
            if line.startswith("history_count="):
                try:
                    history_count = int(line.split("=", 1)[1])
                except ValueError:
                    history_count = 0
        if history_count < 1:
            return {
                "ok": False,
                "status": "error",
                "detail": "Windows accepted the toast request but did not keep it in notification history.",
                "history_count": history_count,
            }
        return {
            "ok": True,
            "status": "sent",
            "lock_screen_safe": True,
            "body": GENERIC_BODY,
            "app_id": APP_ID,
            "sound": sound,
            "history_count": history_count,
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "error", "detail": str(exc)[:400]}
