import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    app_name: str = "MarginPact AI"
    app_version: str = "0.1.0-mvp"
    db_path: str = os.environ.get("MARGINPACT_DB_PATH", "marginpact_local.db")
    secret_key: str = os.environ.get("MARGINPACT_SECRET_KEY", "dev-local-ephemeral-secret-change-in-prod")
    ai_provider: str = os.environ.get("MARGINPACT_AI_PROVIDER", "offline_deterministic")
    max_upload_bytes: int = 10 * 1024 * 1024
    token_ttl_seconds: int = 3600 * 8

settings = Settings()
