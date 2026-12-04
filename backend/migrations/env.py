"""Alembic environment: all four schemas (identity, settings, workspace, migration)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from app.db.models import SCHEMAS, Base

config = context.config
target_metadata = Base.metadata


def _url():
    url = config.attributes.get("connection_url")
    if url is None:  # CLI use: read backend/.env
        from app.config import Settings

        url = Settings().database_url
    return url


def _include_name(name, type_, parent_names):
    if type_ == "schema":
        return name in SCHEMAS
    return True


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      include_schemas=True, include_name=_include_name, version_table_schema="public")
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, include_schemas=True,
                          include_name=_include_name, version_table_schema="public", compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
