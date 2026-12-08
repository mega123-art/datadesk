"""Application configuration — typed settings from environment variables.

Lives at the package root (composition layer), NOT inside a domain:
configuration is wiring, and domains must stay technology-agnostic.
Values come from DATADESK_* environment variables or a local .env file.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DATADESK_",
        env_file=".env",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://datadesk:datadesk@localhost:54320/datadesk"


def get_settings() -> Settings:
    return Settings()
