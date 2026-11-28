"""initial schema (registry, jobs, intelligence, outbox, audit, guardrails)

Revision ID: 0001
Revises:
"""

from __future__ import annotations

import os
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

_SQL = Path(__file__).with_name("0001_initial.sql")


def upgrade() -> None:
    # Run the file through the raw Psycopg connection so that '%' in RAISE messages and ':' in
    # PL/pgSQL are never interpreted as bind-parameter syntax, and so everything stays inside
    # Alembic's transaction.
    raw = op.get_bind().connection.driver_connection
    with raw.cursor() as cur:
        cur.execute(_SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    if os.environ.get("JOBAGENT_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrading 0001 drops the whole 'app' schema (all registry, job and audit data). "
            "Take a backup, then set JOBAGENT_ALLOW_DESTRUCTIVE_DOWNGRADE=1 to proceed."
        )
    op.execute("DROP SCHEMA IF EXISTS app CASCADE")
