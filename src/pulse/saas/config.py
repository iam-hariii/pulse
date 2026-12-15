from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class SaaSSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PULSE_",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "Pulse SaaS"

    environment: Literal[
        "development",
        "testing",
        "staging",
        "production",
    ] = "development"

    database_url: SecretStr

    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=10, ge=0, le=100)
    database_pool_timeout: int = Field(default=30, ge=1, le=120)
    database_connect_timeout: int = Field(default=5, ge=1, le=60)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("Invalid database URL") from None

        if url.drivername != "postgresql+psycopg":
            raise ValueError("Pulse SaaS requires PostgreSQL with Psycopg")

        if not url.database:
            raise ValueError("Database name is required")

        return value


@lru_cache(maxsize=1)
def get_settings() -> SaaSSettings:
    return SaaSSettings()
