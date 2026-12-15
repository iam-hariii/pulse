import pytest
from pydantic import ValidationError

from pulse.saas.config import SaaSSettings

VALID_URL = "postgresql+psycopg://pulse:test-password@localhost:5432/pulse_saas"


def test_valid_database_configuration():
    settings = SaaSSettings(
        database_url=VALID_URL,
    )

    assert settings.database_pool_size == 5
    assert settings.database_max_overflow == 10


def test_database_password_is_masked():
    settings = SaaSSettings(
        database_url=VALID_URL,
    )

    assert "test-password" not in repr(settings)


def test_invalid_database_driver():
    with pytest.raises(ValidationError):
        SaaSSettings(
            database_url="sqlite:///pulse.db",
        )


def test_invalid_database_pool_size():
    with pytest.raises(ValidationError):
        SaaSSettings(
            database_url=VALID_URL,
            database_pool_size=0,
        )


def test_missing_database_name():
    with pytest.raises(ValidationError):
        SaaSSettings(
            database_url=("postgresql+psycopg://pulse:test-password@localhost"),
        )
