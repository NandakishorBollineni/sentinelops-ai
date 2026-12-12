"""Application settings.

Configuration comes from the environment only. Nothing secret is ever
committed: `.env.example` lists the variables, and a non-local environment
refuses to start with the development defaults still in place.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"

Environment = Literal["local", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="SENTINELOPS_",
        extra="ignore",
        case_sensitive=False,
    )

    # --- application -------------------------------------------------
    app_name: str = "SentinelOps AI"
    api_version: str = "v1"
    api_v1_prefix: str = "/api/v1"
    environment: Environment = "local"
    debug: bool = False
    log_level: str = "INFO"

    # --- database ----------------------------------------------------
    # SQLite is the zero-dependency local fallback. Production uses Postgres:
    #   postgresql+psycopg://user:pass@host:5432/sentinelops
    database_url: str = "sqlite+pysqlite:///./sentinelops.db"
    db_echo: bool = False
    db_pool_size: int = 5
    db_pool_max_overflow: int = 10

    # --- auth --------------------------------------------------------
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60
    password_min_length: int = 10
    bcrypt_rounds: int = 12

    # --- alert ingestion --------------------------------------------
    # Master secret for webhook signatures. Empty means "derive one from
    # jwt_secret", which is fine locally and must be set explicitly in production.
    webhook_secret: str = ""
    webhook_timestamp_tolerance_seconds: int = 300
    dedup_window_minutes: int = 15
    correlation_window_minutes: int = 30

    # --- tenancy / rbac ---------------------------------------------
    default_organization_role: str = "owner"

    # --- infrastructure provider ------------------------------------
    # "mock" runs the whole product with zero cloud credentials.
    # "aws" is a typed stub until Phase 3 wires boto3 + read-only IAM roles.
    infrastructure_provider: Literal["mock", "aws"] = "mock"
    aws_region: str = "us-east-1"

    # --- http --------------------------------------------------------
    # NoDecode: pydantic-settings would otherwise try to JSON-decode a
    # list-typed value straight from the environment, so the documented
    # "https://a,https://b" form raised JSONDecodeError before any validator
    # ran. The validator below accepts both that form and a JSON array.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                except ValueError:
                    parsed = None
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _pin_postgres_driver(cls, value: str) -> str:
        """Use psycopg 3 for every Postgres URL.

        Hosts hand out plain ``postgres://`` or ``postgresql://`` URLs, which
        SQLAlchemy maps to psycopg2 - a driver this project does not ship. The
        scheme is rewritten here so the app and Alembic agree on one driver.
        """
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://") :]
        if value.startswith("postgresql://"):
            value = "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    @field_validator("jwt_secret")
    @classmethod
    def _secret_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("jwt_secret must not be empty")
        return value

    @model_validator(mode="after")
    def _production_hardening(self) -> "Settings":
        if self.environment in ("staging", "production"):
            if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32:
                raise ValueError(
                    "jwt_secret must be set to a random value of at least 32 characters "
                    f"when environment={self.environment}"
                )
            if self.debug:
                raise ValueError("debug must be false outside local/test")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def docs_enabled(self) -> bool:
        """OpenAPI docs are on for local/test and off in production by default."""
        return self.environment != "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Test helper: re-read the environment after monkeypatching."""
    get_settings.cache_clear()
