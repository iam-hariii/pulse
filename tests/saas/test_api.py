from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from pulse.saas.app import create_app
from pulse.saas.config import get_settings
from pulse.saas.database.session import (
    get_engine,
    get_session_factory,
)

VALID_URL = "postgresql+psycopg://pulse:test-password@localhost:5432/pulse_saas_test"


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("PULSE_DATABASE_URL", VALID_URL)

    yield

    if get_engine.cache_info().currsize:
        get_engine().dispose()

    get_session_factory.cache_clear()
    get_engine.cache_clear()
    get_settings.cache_clear()


@pytest.fixture
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_endpoint(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "service": "pulse-saas",
    }


def test_readiness_database_available(client):
    with patch(
        "pulse.saas.app.check_database_connection",
        return_value=True,
    ):
        response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "database": "available",
    }


def test_readiness_database_unavailable(client):
    with patch(
        "pulse.saas.app.check_database_connection",
        return_value=False,
    ):
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "database": "unavailable",
    }


def test_readiness_handles_database_exception(client):
    error = OperationalError(
        "SELECT 1",
        {},
        Exception("Database connection failed"),
    )

    with patch(
        "pulse.saas.app.check_database_connection",
        side_effect=error,
    ):
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"


def test_health_remains_available_during_database_failure(client):
    with patch(
        "pulse.saas.app.check_database_connection",
        return_value=False,
    ):
        assert client.get("/ready").status_code == 503
        assert client.get("/health").status_code == 200


def test_readiness_does_not_expose_credentials(client):
    secret = "sensitive-database-password"

    error = OperationalError(
        "SELECT 1",
        {},
        Exception(secret),
    )

    with patch(
        "pulse.saas.app.check_database_connection",
        side_effect=error,
    ):
        response = client.get("/ready")

    assert response.status_code == 503
    assert secret not in response.text
    assert "SELECT 1" not in response.text


def test_readiness_recovers_after_database_failure(client):
    with patch(
        "pulse.saas.app.check_database_connection",
        side_effect=[False, True],
    ):
        assert client.get("/ready").status_code == 503
        assert client.get("/ready").status_code == 200


def test_unknown_endpoint(client):
    response = client.get("/nonexistent")

    assert response.status_code == 404


def test_unsupported_http_method(client):
    response = client.post("/health")

    assert response.status_code == 405


def test_invalid_configuration_prevents_startup(monkeypatch):
    monkeypatch.setenv(
        "PULSE_DATABASE_URL",
        "sqlite:///invalid.db",
    )

    get_settings.cache_clear()

    with pytest.raises(ValidationError), TestClient(create_app()):
        pass


def test_shutdown_disposes_database_engine():
    engine = get_engine()

    with patch.object(
        engine,
        "dispose",
        wraps=engine.dispose,
    ) as dispose:
        with TestClient(create_app()):
            get_session_factory()

        dispose.assert_called_once()

    assert get_engine.cache_info().currsize == 0
    assert get_session_factory.cache_info().currsize == 0
