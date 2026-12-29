from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ICFCMA_DATA_DIR", str(ROOT / "data")))


def _read_or_create_secret() -> str:
    env_secret = os.environ.get("ICFCMA_SECRET_KEY", "").strip()
    if env_secret:
        return env_secret
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "secret.key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    value = secrets.token_urlsafe(48)
    path.write_text(value, encoding="utf-8")
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    icfcma_host: str = "127.0.0.1"
    icfcma_port: int = 8080
    icfcma_public_base_url: str = "http://127.0.0.1:8080"
    icfcma_secret_key: str = ""
    icfcma_bootstrap_admin_email: str = "Bha.aldan@uoa.edu.iq"
    icfcma_bootstrap_admin_password: str = ""
    icfcma_data_dir: str = ""

    gmail_smtp_host: str = "smtp.gmail.com"
    gmail_smtp_port: int = 587
    gmail_smtp_user: str = ""
    gmail_smtp_password: str = ""
    gmail_from: str = ""
    gmail_oauth_client_id: str = ""
    gmail_oauth_client_secret: str = ""

    edas_conference_id: str = "36132"
    edas_track_id: str = "142135"
    edas_conference_url: str = ""

    scopus_api_key: str = ""
    orcid_client_id: str = ""
    orcid_client_secret: str = ""
    crossref_mailto: str = "Bha.aldan@uoa.edu.iq"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:14b"

    icfcma_mcp_resource_url: str = "http://127.0.0.1:8080/mcp"
    icfcma_allowed_hosts: str = ""
    icfcma_tls_certfile: str = ""
    icfcma_tls_keyfile: str = ""
    icfcma_public_deployment: bool = False
    icfcma_gateway_host: str = "127.0.0.1"
    icfcma_gateway_port: int = 8081
    icfcma_origin_url: str = "http://127.0.0.1:8080"

    @property
    def data_dir(self) -> Path:
        if self.icfcma_data_dir:
            return Path(self.icfcma_data_dir)
        return DATA_DIR

    @property
    def db_path(self) -> Path:
        return self.data_dir / "icfcma.db"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def secret_key(self) -> str:
        return self.icfcma_secret_key.strip() or _read_or_create_secret()


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()
