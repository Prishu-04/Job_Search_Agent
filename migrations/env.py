"""Alembic environment.

The schema is SQL-first (see migrations/versions/*.sql), so there is no SQLAlchemy metadata and no
autogenerate. SQLAlchemy is used here only as Alembic's engine.
"""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

config = context.config


def _database_url() -> str:
    url = os.environ.get("JOBAGENT_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("JOBAGENT_DATABASE_URL is not set; refusing to run migrations.")
    # Psycopg 3 is the only supported driver; SQLAlchemy needs the explicit dialect marker.
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline migrations are not supported; run against a database.")
run_migrations_online()
