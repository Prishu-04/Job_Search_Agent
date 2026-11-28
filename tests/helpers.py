"""Row factories for database tests. All inserts run inside the per-test transaction."""

from __future__ import annotations

import itertools
from contextlib import contextmanager

import psycopg

_seq = itertools.count(1)


@contextmanager
def expect_db_error(conn: psycopg.Connection, sqlstate: str):
    """Run a statement that must fail with `sqlstate`, isolated in a savepoint."""
    try:
        with conn.transaction():
            yield
    except psycopg.Error as exc:
        assert exc.sqlstate == sqlstate, f"expected SQLSTATE {sqlstate}, got {exc.sqlstate}: {exc}"
    else:
        raise AssertionError(f"expected a database error with SQLSTATE {sqlstate}, but none was raised")


def approval(conn, action: str = "change_recipient", status: str = "approved"):
    decided = status in {"approved", "rejected"}
    return conn.execute(
        "INSERT INTO app.approvals (action_type, subject_ref, status, requested_by, decided_by, decided_at)"
        " VALUES (%s, 'test', %s, 'tester', %s, CASE WHEN %s THEN now() END) RETURNING id",
        (action, status, "operator" if decided else None, decided),
    ).fetchone()[0]


def company(conn, domain: str | None = None):
    n = next(_seq)
    return conn.execute(
        "INSERT INTO app.companies (canonical_name, official_domain, evidence_url, confidence)"
        " VALUES (%s, %s, %s, 0.9) RETURNING id",
        (f"Company {n}", domain or f"company{n}.example.com", f"https://company{n}.example.com/about"),
    ).fetchone()[0]


def source(conn, company_id, **overrides):
    n = next(_seq)
    row = {
        "careers_url": f"https://careers{n}.example.com/jobs",
        "ats_vendor": "greenhouse",
        "access_method": "public_ats_api",
        "endpoint_url": f"https://boards-api.example.com/v1/boards/b{n}/jobs",
        "status": "candidate",
        "verification_status": "unverified",
        "risk_level": "low",
        "polling_interval_seconds": 720,
    }
    row.update(overrides)
    cols = ["company_id", *row]
    vals = [company_id, *row.values()]
    return conn.execute(
        f"INSERT INTO app.sources ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
        vals,
    ).fetchone()[0]


def job(conn, source_id, company_id, source_job_id: str | None = None, title: str = "Software Engineer"):
    n = next(_seq)
    return conn.execute(
        "INSERT INTO app.jobs (source_id, company_id, source_job_id, title, normalized_title, source_url)"
        " VALUES (%s, %s, %s, %s, lower(%s), %s) RETURNING id",
        (source_id, company_id, source_job_id or f"J{n}", title, title, f"https://careers.example.com/j/{n}"),
    ).fetchone()[0]


def version(conn, job_id, n: int = 1, completeness: str = "complete", text: str = "Verbatim description."):
    h = f"{next(_seq):064x}"
    return conn.execute(
        "INSERT INTO app.job_versions (job_id, version_no, retrieved_at, source_url, content_hash,"
        " description_completeness, raw_description) VALUES (%s, %s, now(), 'https://x.example.com/j', %s, %s, %s)"
        " RETURNING id",
        (job_id, n, h, completeness, text),
    ).fetchone()[0]


def recipient(conn, email: str = "owner@example.com"):
    return conn.execute(
        "INSERT INTO app.recipients (email, approval_id) VALUES (%s, %s) RETURNING id",
        (email, approval(conn, "change_recipient")),
    ).fetchone()[0]


def outbox(conn, recipient_id, key: str | None = None, **overrides):
    row = {
        "idempotency_key": key or f"key-{next(_seq):020d}",
        "recipient_id": recipient_id,
        "kind": "job_pdf",
        "subject": "New job: Software Engineer",
        "body_text": "See attachment.",
    }
    row.update(overrides)
    cols = list(row)
    return conn.execute(
        f"INSERT INTO app.outbox ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
        list(row.values()),
    ).fetchone()[0]
