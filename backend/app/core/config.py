"""Typed settings loaded from environment variables / .env.

Spring analogue: a @ConfigurationProperties class. Pydantic validates types on startup,
so a missing or malformed variable fails fast instead of at first use.
"""

import base64
import hashlib
import logging
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

log = logging.getLogger(__name__)

# backend/app/core/config.py -> repo root. Inside the container the repo's agent/ is mounted at
# /agent, which is what this resolves to there (/app/app/core/config.py -> /).
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _dev_secret(name: str, size: int = 32) -> str:
    """Deterministic, obviously-insecure secret for dev/test only."""
    raw = hashlib.sha256(f"dentavoice-dev-only-{name}".encode()).digest()[:size]
    return base64.b64encode(raw).decode()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    app_env: Literal["dev", "test", "staging", "prod"] = "dev"
    log_level: str = "INFO"

    # App connections use the non-owner role so Row Level Security applies.
    database_url: str = (
        "postgresql+asyncpg://dentavoice_app:dentavoice_app@localhost:5433/dentavoice"
    )
    # Migrations and the seed script run as the schema owner (bypasses RLS).
    migrations_database_url: str = (
        "postgresql+asyncpg://dentavoice:dentavoice@localhost:5433/dentavoice"
    )
    # Password for the app role; the migration creates/updates the role with it.
    app_db_password: str = "dentavoice_app"  # noqa: S105 - dev default; set APP_DB_PASSWORD elsewhere

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    public_app_url: str = "http://localhost:3000"
    public_api_url: str = "http://localhost:8000"

    agent_dir: Path = _REPO_ROOT / "agent"

    # Secrets. Required in staging/prod; dev/test fall back to fixed insecure values.
    encryption_kek: str = ""  # base64, 32 bytes. Prod design: replaced by AWS KMS.
    jwt_secret: str = ""
    vapi_webhook_secret: str = ""
    session_cookie_name: str = "dv_session"
    session_hours: int = 12

    # Vapi
    vapi_api_key: str = ""  # private key, server side only
    vapi_public_key: str = ""  # public key for the browser web-call SDK
    vapi_assistant_id: str = ""
    vapi_server_credential_id: str = ""  # Bearer credential created in the Vapi dashboard
    vapi_api_base: str = "https://api.vapi.ai"

    # Anthropic (simulator + evals). The SDK reads ANTHROPIC_API_KEY itself.
    anthropic_api_key: str = ""

    # Google Calendar OAuth (per clinic)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:3000/api/integrations/google/callback"

    # Open Dental: our developer key (one per vendor); each clinic adds its own customer key.
    open_dental_developer_key: str = ""

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _secrets(self) -> "Settings":
        missing = []
        for name in ("encryption_kek", "jwt_secret", "vapi_webhook_secret"):
            if not getattr(self, name):
                if self.app_env in ("staging", "prod"):
                    missing.append(name.upper())
                else:
                    setattr(self, name, _dev_secret(name))
        if missing:
            raise ValueError(f"Missing required secrets for {self.app_env}: {', '.join(missing)}")
        return self

    @property
    def is_dev_like(self) -> bool:
        return self.app_env in ("dev", "test")


@lru_cache
def get_settings() -> Settings:
    """Singleton accessor; usable as a FastAPI dependency and overridable in tests."""
    return Settings()
