from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from pulse.saas.config import get_settings
from pulse.saas.database.base import Base
from pulse.saas.identity import models as identity_models
from pulse.saas.tenants import models as tenant_models

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Explicitly register all SaaS models.
REGISTERED_MODELS = (
    tenant_models.Organization,
    identity_models.User,
    identity_models.Membership,
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    settings = get_settings()

    context.configure(
        url=settings.database_url.get_secret_value(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    settings = get_settings()

    engine = create_engine(
        settings.database_url.get_secret_value(),
        poolclass=pool.NullPool,
        hide_parameters=True,
    )

    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
