from __future__ import annotations

from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import IntegrationState


def ollama_status(db: Session | None = None) -> dict:
    settings = get_settings()
    try:
        with httpx.Client(timeout=8.0) as client:
            response = client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
        if response.status_code >= 400:
            result = {
                "ok": False,
                "status": "error",
                "http_status": response.status_code,
                "detail": response.text[:500],
            }
        else:
            models = [m.get("name") for m in response.json().get("models", [])]
            result = {
                "ok": True,
                "status": "ok",
                "base_url": settings.ollama_base_url,
                "configured_model": settings.ollama_model,
                "models": models,
                "model_available": settings.ollama_model in models
                or any(settings.ollama_model.split(":")[0] in (name or "") for name in models),
            }
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "status": "unavailable", "detail": str(exc)}
    if db is not None:
        row = db.query(IntegrationState).filter_by(name="ollama").first()
        if not row:
            row = IntegrationState(name="ollama")
            db.add(row)
        row.configured = True
        row.last_status = result["status"]
        row.last_detail = str(result)[:2000]
        row.last_checked_at = datetime.now(timezone.utc)
        db.commit()
    return result


def generate(prompt: str, system: str = "") -> dict:
    settings = get_settings()
    payload = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2},
    }
    if system:
        payload["system"] = system
    try:
        with httpx.Client(timeout=120.0) as client:
            response = client.post(f"{settings.ollama_base_url.rstrip('/')}/api/generate", json=payload)
        if response.status_code >= 400:
            return {
                "ok": False,
                "status": "error",
                "http_status": response.status_code,
                "detail": response.text[:800],
            }
        data = response.json()
        return {
            "ok": True,
            "status": "ok",
            "model": data.get("model", settings.ollama_model),
            "response": data.get("response", ""),
            "source": "local_ollama",
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "unavailable", "detail": str(exc)}
