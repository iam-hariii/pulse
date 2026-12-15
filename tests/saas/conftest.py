import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session


@pytest.fixture(scope="session")
def db_engine():
    database_url = os.getenv("PULSE_TEST_DATABASE_URL")

    if not database_url:
        pytest.fail("PULSE_TEST_DATABASE_URL is required")

    url = make_url(database_url)

    if url.drivername != "postgresql+psycopg" or url.database != "pulse_saas_test":
        pytest.fail("Integration tests require the isolated test database")

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine):
    with db_engine.connect() as connection:
        transaction = connection.begin()

        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )

        try:
            yield session
        finally:
            session.close()

            if transaction.is_active:
                transaction.rollback()
