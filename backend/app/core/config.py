"""Typed settings loaded from environment variables / .env.

Spring analogue: a @ConfigurationProperties class. Pydantic validates types on startup,
so a missing or malformed variable fails fast instead of at first use.
"""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    app_env: Literal["dev", "test", "staging", "prod"] = "dev"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://dentavoice:dentavoice@localhost:5433/dentavoice"

    # Comma-separated in the env var, list in code.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Singleton accessor; usable as a FastAPI dependency and overridable in tests."""
    return Settings()
