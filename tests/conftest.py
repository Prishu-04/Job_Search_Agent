from __future__ import annotations

import os
import pathlib
from urllib.parse import urlsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config

# Restrict LangGraph checkpoint deserialization to safe types in every test run.
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _test_url() -> str:
    url = os.environ.get("JOBAGENT_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("JOBAGENT_TEST_DATABASE_URL not set; database tests skipped")
    if not urlsplit(url).path.lstrip("/").endswith("_test"):
        pytest.fail("JOBAGENT_TEST_DATABASE_URL must point at a database whose name ends in _test")
    return url


@pytest.fixture(scope="session")
def migrated_url():
    """Fresh 'app' schema from the real migration, plus the production role grants."""
    url = _test_url()
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS app CASCADE")
        c.execute("DROP TABLE IF EXISTS public.alembic_version")
    previous = os.environ.get("JOBAGENT_DATABASE_URL")
    os.environ["JOBAGENT_DATABASE_URL"] = url
    try:
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "migrations"))
        command.upgrade(cfg, "head")
    finally:
        if previous is None:
            os.environ.pop("JOBAGENT_DATABASE_URL", None)
        else:
            os.environ["JOBAGENT_DATABASE_URL"] = previous
    with psycopg.connect(url, autocommit=True) as c:
        c.execute((ROOT / "deploy" / "db" / "roles.sql").read_text(encoding="utf-8"))
    return url


@pytest.fixture
def conn(migrated_url):
    """One transaction per test; everything is rolled back afterwards."""
    c = psycopg.connect(migrated_url)
    try:
        yield c
    finally:
        c.rollback()
        c.close()
