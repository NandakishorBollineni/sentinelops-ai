"""Settings parsing.

List-valued settings are documented as plain comma-separated environment
variables (.env.example, docs/deployment, render.yaml). pydantic-settings
JSON-decodes complex fields before validators run, so those documented values
used to crash the container at import time with JSONDecodeError.
"""

from __future__ import annotations

from app.core.config import Settings


def _settings(monkeypatch, value: str) -> Settings:
    monkeypatch.setenv("SENTINELOPS_CORS_ORIGINS", value)
    monkeypatch.setenv("SENTINELOPS_ENVIRONMENT", "local")
    return Settings(_env_file=None)


def test_cors_origins_accepts_a_single_plain_origin(monkeypatch):
    assert _settings(monkeypatch, "http://localhost:5173").cors_origins == [
        "http://localhost:5173"
    ]


def test_cors_origins_accepts_comma_separated_origins(monkeypatch):
    settings = _settings(monkeypatch, "https://a.example, https://b.example")
    assert settings.cors_origins == ["https://a.example", "https://b.example"]


def test_cors_origins_still_accepts_a_json_array(monkeypatch):
    settings = _settings(monkeypatch, '["https://a.example"]')
    assert settings.cors_origins == ["https://a.example"]


def test_database_url_pins_the_psycopg_driver(monkeypatch):
    """Render hands out postgresql://, which SQLAlchemy maps to psycopg2."""
    monkeypatch.setenv("SENTINELOPS_DATABASE_URL", "postgresql://u:p@h:5432/db")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@h:5432/db"


def test_heroku_style_database_url_is_normalised(monkeypatch):
    monkeypatch.setenv("SENTINELOPS_DATABASE_URL", "postgres://u:p@h:5432/db")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@h:5432/db"


def test_sqlite_urls_are_left_alone(monkeypatch):
    monkeypatch.setenv("SENTINELOPS_DATABASE_URL", "sqlite+pysqlite:///./x.db")
    assert Settings(_env_file=None).database_url == "sqlite+pysqlite:///./x.db"


def test_scenario_dir_can_be_pointed_at_a_packaged_catalog(monkeypatch, tmp_path):
    """The image has no source tree; the catalog path comes from the environment."""
    from app.integrations.infrastructure import scenarios

    monkeypatch.setenv("SENTINELOPS_SCENARIO_DIR", str(tmp_path))
    assert scenarios.default_scenario_dir() == tmp_path
