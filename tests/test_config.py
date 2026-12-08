"""Configuration tests: defaults, env override, and type validation."""

import pytest

from datadesk.config import Settings, get_settings


def test_default_matches_docker_compose() -> None:
    settings = Settings(_env_file=None)
    assert settings.database_url == (
        "postgresql+psycopg://datadesk:datadesk@localhost:54320/datadesk"
    )


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATADESK_DATABASE_URL", "postgresql+psycopg://u:p@dbhost:5433/other")
    settings = get_settings()
    assert settings.database_url == "postgresql+psycopg://u:p@dbhost:5433/other"


def test_get_settings_returns_settings() -> None:
    assert isinstance(get_settings(), Settings)
