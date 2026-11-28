"""Least-privilege grants from deploy/db/roles.sql, exercised with SET ROLE."""

from __future__ import annotations

import pytest

import helpers as h

pytestmark = pytest.mark.db

DENIED = "42501"  # insufficient_privilege


@pytest.fixture
def world(conn):
    """Rows created as the schema owner, then each test assumes a restricted role."""
    cid = h.company(conn)
    sid = h.source(conn, cid)
    jid = h.job(conn, sid, cid)
    vid = h.version(conn, jid)
    rid = h.recipient(conn)
    oid = h.outbox(conn, rid)
    aid = h.approval(conn, "other", "pending")
    return dict(company=cid, source=sid, job=jid, version=vid, recipient=rid, outbox=oid, approval=aid)


def as_role(conn, role):
    conn.execute("RESET ROLE")
    conn.execute(f"SET ROLE {role}")


def test_agent_can_propose_and_audit_but_nothing_else(conn, world):
    as_role(conn, "app_agent")
    conn.execute("SELECT count(*) FROM app.companies").fetchone()
    conn.execute("INSERT INTO app.proposals (kind, payload) VALUES ('company', '{\"name\": \"Acme\"}')")
    conn.execute("INSERT INTO app.agent_memory (namespace, key, value) VALUES ('company_discovery', 'k', '{}')")
    forbidden = [
        ("UPDATE app.sources SET status = 'paused'", ()),
        (
            "INSERT INTO app.sources (company_id, careers_url, access_method) VALUES (%s, 'https://x.example.com', 'public_ats_api')",
            (world["company"],),
        ),
        ("SELECT * FROM app.recipients", ()),
        ("SELECT * FROM app.outbox", ()),
        ("SELECT * FROM app.approvals", ()),
        ("SELECT * FROM app.system_flags", ()),
        (
            "INSERT INTO app.outbox (idempotency_key, recipient_id, kind, subject, body_text) VALUES ('k' || repeat('x', 20), %s, 'job_pdf', 's', 'b')",
            (world["recipient"],),
        ),
        ("DELETE FROM app.jobs", ()),
        ("SELECT app.engage_kill_switch('x', 'agent')", ()),
        ("SELECT app.release_kill_switch('x', 'agent')", ()),
    ]
    for sql, params in forbidden:
        with h.expect_db_error(conn, DENIED):
            conn.execute(sql, params)


def test_service_runs_the_pipeline_but_cannot_self_approve_or_delete(conn, world):
    as_role(conn, "app_service")
    conn.execute("UPDATE app.sources SET status = 'paused' WHERE id = %s", (world["source"],))
    conn.execute("UPDATE app.outbox SET attempts = attempts + 1 WHERE id = %s", (world["outbox"],))
    conn.execute("INSERT INTO app.job_events (job_id, event_type) VALUES (%s, 'new')", (world["job"],))
    conn.execute(  # may REQUEST an approval
        "INSERT INTO app.approvals (action_type, subject_ref, requested_by) VALUES ('change_recipient', 'x', 'svc')"
    )
    forbidden = [
        # self-approval, three ways
        "INSERT INTO app.approvals (action_type, subject_ref, status, requested_by, decided_by, decided_at) VALUES ('other', 'x', 'approved', 'svc', 'svc', now())",
        f"UPDATE app.approvals SET status = 'approved', decided_by = 'svc', decided_at = now() WHERE id = '{world['approval']}'",
        "DELETE FROM app.approvals",
        # recipients / policy are owner-only
        "INSERT INTO app.recipients (email, approval_id) VALUES ('x@example.com', gen_random_uuid())",
        "UPDATE app.recipients SET is_active = false",
        # no deletes, no edits to immutable history
        "DELETE FROM app.jobs",
        "DELETE FROM app.outbox",
        "UPDATE app.job_versions SET raw_description = 'x'",
        "UPDATE app.audit_log SET actor = 'x'",
        # control plane
        "UPDATE app.system_flags SET value = '{\"engaged\": false}'",
        "SELECT app.release_kill_switch('x', 'svc')",
        "TRUNCATE app.jobs",
    ]
    for sql in forbidden:
        with h.expect_db_error(conn, DENIED):
            conn.execute(sql)


def test_service_can_engage_but_not_release_the_kill_switch(conn, world):
    as_role(conn, "app_service")
    conn.execute("SELECT app.engage_kill_switch('quota abuse suspected', 'svc-worker')")
    with h.expect_db_error(conn, DENIED):
        conn.execute("SELECT app.release_kill_switch('nope', 'svc-worker')")
    conn.execute("RESET ROLE")
    assert conn.execute("SELECT app.kill_switch_engaged()").fetchone()[0] is True


def test_operator_decides_approvals_and_releases_kill_switch(conn, world):
    conn.execute("SELECT app.engage_kill_switch('drill', 'tester')")
    as_role(conn, "app_operator")
    conn.execute(
        "UPDATE app.approvals SET status = 'approved', decided_by = 'owner', decided_at = now() WHERE id = %s",
        (world["approval"],),
    )
    conn.execute("SELECT app.release_kill_switch('drill finished', 'owner')")
    with h.expect_db_error(conn, DENIED):  # even the operator cannot rewrite history
        conn.execute("DELETE FROM app.audit_log")
    with h.expect_db_error(conn, DENIED):  # nor edit what an approval was for
        conn.execute("UPDATE app.approvals SET payload = '{}'")


def test_readonly_can_read_but_not_write(conn, world):
    as_role(conn, "app_readonly")
    assert conn.execute("SELECT count(*) FROM app.jobs").fetchone()[0] >= 1
    for sql in ("INSERT INTO app.audit_log (actor, action, subject) VALUES ('a', 'b', 'c')", "DELETE FROM app.jobs"):
        with h.expect_db_error(conn, DENIED):
            conn.execute(sql)
