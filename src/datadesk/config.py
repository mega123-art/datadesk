"""Application configuration — typed settings from environment variables.

Lives at the package root (composition layer), NOT inside a domain:
configuration is wiring, and domains must stay technology-agnostic.
Values come from DATADESK_* environment variables or a local .env file.
Anthropic credentials are read by its SDK itself (ANTHROPIC_API_KEY or
`ant auth login`), so they never pass through this object.
"""

from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DATADESK_",
        env_file=".env",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://datadesk:datadesk@localhost:54320/datadesk"

    # Language model (ADR-0003). OpenRouter is the optional second provider.
    model_provider: Literal["anthropic", "openrouter"] = "anthropic"
    model_name: str = "claude-opus-5-5"
    openrouter_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DATADESK_OPENROUTER_API_KEY", "OPENROUTER_API_KEY"),
    )


def get_settings() -> Settings:
    return Settings()
