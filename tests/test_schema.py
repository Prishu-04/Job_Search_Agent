"""Schema guardrails, exercised against a real PostgreSQL (needs JOBAGENT_TEST_DATABASE_URL)."""

from __future__ import annotations

import re

import pytest

import helpers as h
from jobagent.domain.common import DOMAIN_RE, HTTPS_URL_RE, USAGE_NOT_SPECIFIED
from jobagent.domain.enums import (
    AccessMethod,
    AgentRole,
    AtsVendor,
    DescriptionCompleteness,
    JobEventType,
    JobStatus,
    Provenance,
    RequirementLevel,
    RiskLevel,
    RunStatus,
    SkillCategory,
    SourceStatus,
    VerificationStatus,
    WorkMode,
)

pytestmark = pytest.mark.db

CHECK = "23514"
UNIQUE = "23505"
APPEND_ONLY = "55000"
FK = "23503"


def test_migration_applied(conn):
    assert conn.execute("SELECT version_num FROM public.alembic_version").fetchone()[0] == "0001"
    n = conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'app'").fetchone()[0]
    assert n >= 28


# ---- Python enums and SQL CHECK lists must not drift --------------------------------------------

ENUM_COLUMNS = [
    ("companies", "verification_status", VerificationStatus),
    ("sources", "verification_status", VerificationStatus),
    ("sources", "status", SourceStatus),
    ("sources", "access_method", AccessMethod),
    ("sources", "risk_level", RiskLevel),
    ("sources", "ats_vendor", AtsVendor),
    ("jobs", "status", JobStatus),
    ("jobs", "work_mode", WorkMode),
    ("job_versions", "description_completeness", DescriptionCompleteness),
    ("job_events", "event_type", JobEventType),
    ("job_skills", "requirement_level", RequirementLevel),
    ("job_skills", "provenance", Provenance),
    ("job_skills", "category", SkillCategory),
    ("agent_runs", "role", AgentRole),
    ("agent_runs", "status", RunStatus),
]


@pytest.mark.parametrize(("table", "column", "enum"), ENUM_COLUMNS)
def test_enum_matches_check_constraint(conn, table, column, enum):
    defs = [
        r[0]
        for r in conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'c'",
            (f"app.{table}",),
        )
    ]
    pattern = re.compile(rf"\b{column}\s*=\s*ANY\s*\(ARRAY\[(.*?)\]\)")
    found: set[str] = set()
    for d in defs:
        m = pattern.search(d)
        if m:
            found |= set(re.findall(r"'([^']*)'", m.group(1)))
    assert found == {e.value for e in enum}


# ---- Python regexes and SQL CHECK regexes must agree --------------------------------------------

DOMAINS = [
    ("example.com", True),
    ("a-b.co.uk", True),
    ("xn--80ak6aa92e.com", True),
    ("Example.com", False),
    ("exa mple.com", False),
    ("-a.com", False),
    ("a-.com", False),
    ("localhost", False),
    ("http://x.com", False),
    ("x.com/path", False),
    ("x.com:443", False),
    ("user@x.com", False),
    ("a..com", False),
]


@pytest.mark.parametrize(("domain", "ok"), DOMAINS)
def test_domain_regex_parity(conn, domain, ok):
    assert bool(DOMAIN_RE.fullmatch(domain)) is ok
    if ok:
        h.company(conn, domain)
    else:
        with h.expect_db_error(conn, CHECK):
            h.company(conn, domain)


URLS = [
    ("https://boards.example.com/x?y=1", True),
    ("http://example.com", False),
    ("https://user:pw@example.com", False),
    ("https://exa mple.com", False),
    ("ftp://x.com", False),
    ("https://", False),
    ("https://example.com/a b", False),
]


@pytest.mark.parametrize(("url", "ok"), URLS)
def test_https_regex_parity(conn, url, ok):
    cid = h.company(conn)
    assert bool(HTTPS_URL_RE.fullmatch(url)) is ok
    if ok:
        h.source(conn, cid, careers_url=url)
    else:
        with h.expect_db_error(conn, CHECK):
            h.source(conn, cid, careers_url=url)


# ---- companies / sources ------------------------------------------------------------------------


def test_company_domain_is_unique(conn):
    h.company(conn, "dup.example.com")
    with h.expect_db_error(conn, UNIQUE):
        h.company(conn, "dup.example.com")


def test_verified_company_needs_timestamp(conn):
    cid = h.company(conn)
    with h.expect_db_error(conn, CHECK):
        conn.execute("UPDATE app.companies SET verification_status = 'verified' WHERE id = %s", (cid,))
    conn.execute("UPDATE app.companies SET verification_status = 'verified', verified_at = now() WHERE id = %s", (cid,))


def test_source_cannot_be_enabled_without_verification(conn):
    cid = h.company(conn)
    with h.expect_db_error(conn, CHECK):
        h.source(conn, cid, status="enabled")


def test_low_risk_verified_source_can_be_enabled(conn):
    cid = h.company(conn)
    sid = h.source(
        conn,
        cid,
        status="enabled",
        verification_status="verified",
        verified_at=conn.execute("SELECT now()").fetchone()[0],
    )
    assert sid


def test_high_risk_source_needs_a_real_approved_approval(conn):
    cid = h.company(conn)
    verified = {"verification_status": "verified", "verified_at": conn.execute("SELECT now()").fetchone()[0]}
    base = {"access_method": "browser", "risk_level": "high", "status": "enabled", **verified}
    with h.expect_db_error(conn, CHECK):  # no approval id
        h.source(conn, cid, **base)
    with h.expect_db_error(conn, CHECK):  # pending approval
        h.source(conn, cid, approval_id=h.approval(conn, "enable_high_risk_source", "pending"), **base)
    with h.expect_db_error(conn, CHECK):  # wrong approval type
        h.source(conn, cid, approval_id=h.approval(conn, "change_recipient"), **base)
    with h.expect_db_error(conn, CHECK):  # expired approval
        aid = h.approval(conn, "enable_high_risk_source")
        conn.execute("UPDATE app.approvals SET expires_at = now() - interval '1 hour' WHERE id = %s", (aid,))
        h.source(conn, cid, approval_id=aid, **base)
    h.source(conn, cid, approval_id=h.approval(conn, "enable_high_risk_source"), **base)


def test_browser_access_must_be_high_risk(conn):
    with h.expect_db_error(conn, CHECK):
        h.source(conn, h.company(conn), access_method="browser", risk_level="low")


@pytest.mark.parametrize("seconds", [59, 86_401])
def test_polling_interval_bounds(conn, seconds):
    with h.expect_db_error(conn, CHECK):
        h.source(conn, h.company(conn), polling_interval_seconds=seconds)


def test_same_endpoint_cannot_be_registered_twice(conn):
    cid = h.company(conn)
    h.source(conn, cid, endpoint_url="https://api.example.com/jobs")
    with h.expect_db_error(conn, UNIQUE):
        h.source(conn, cid, endpoint_url="https://api.example.com/jobs")


# ---- jobs, versions, events ---------------------------------------------------------------------


def test_job_identity_is_source_plus_source_job_id(conn):
    cid = h.company(conn)
    sid = h.source(conn, cid)
    h.job(conn, sid, cid, "REQ-1")
    with h.expect_db_error(conn, UNIQUE):
        h.job(conn, sid, cid, "REQ-1")


def test_same_title_never_merges_distinct_requisitions(conn):
    cid = h.company(conn)
    sid = h.source(conn, cid)
    a = h.job(conn, sid, cid, "REQ-1", title="Backend Engineer")
    b = h.job(conn, sid, cid, "REQ-2", title="Backend Engineer")
    assert a != b


def test_job_versions_are_immutable(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    vid = h.version(conn, jid)
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.job_versions SET raw_description = 'edited' WHERE id = %s", (vid,))
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("DELETE FROM app.job_versions WHERE id = %s", (vid,))


def test_job_version_hash_and_number_are_unique_per_job(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    h.version(conn, jid, 1)
    with h.expect_db_error(conn, UNIQUE):
        h.version(conn, jid, 1)


def test_job_events_are_append_only_and_updates_list_changes(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    conn.execute("INSERT INTO app.job_events (job_id, event_type) VALUES (%s, 'new')", (jid,))
    with h.expect_db_error(conn, CHECK):
        conn.execute("INSERT INTO app.job_events (job_id, event_type) VALUES (%s, 'updated')", (jid,))
    conn.execute(
        "INSERT INTO app.job_events (job_id, event_type, changed_fields, material)"
        " VALUES (%s, 'updated', '[\"title\"]', true)",
        (jid,),
    )
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.job_events SET material = false WHERE job_id = %s", (jid,))


def test_closed_job_needs_timestamp(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    with h.expect_db_error(conn, CHECK):
        conn.execute("UPDATE app.jobs SET status = 'closed' WHERE id = %s", (jid,))
    conn.execute("UPDATE app.jobs SET status = 'closed', closed_at = now() WHERE id = %s", (jid,))


def test_job_link_cannot_point_to_itself(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    with h.expect_db_error(conn, CHECK):
        conn.execute(
            "INSERT INTO app.job_links (job_id, duplicate_of_id, method, confidence, decided_by)"
            " VALUES (%s, %s, 'content_hash', 0.9, 'dedup')",
            (jid, jid),
        )


# ---- skills -------------------------------------------------------------------------------------


def _skill(conn, vid, **kw):
    row = {
        "name": "Kafka",
        "category": "messaging_streaming",
        "requirement_level": "required",
        "provenance": "explicit",
        "confidence": 0.9,
        "evidence_quote": "experience with Kafka",
        "evidence_section": "Requirements",
    }
    row.update(kw)
    cols = ["job_version_id", *row]
    return conn.execute(
        f"INSERT INTO app.job_skills ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id",
        [vid, *row.values()],
    ).fetchone()[0]


def test_skill_evidence_rules(conn):
    cid = h.company(conn)
    vid = h.version(conn, h.job(conn, h.source(conn, cid), cid))
    sid = _skill(conn, vid)
    assert (
        conn.execute("SELECT usage_description FROM app.job_skills WHERE id = %s", (sid,)).fetchone()[0]
        == USAGE_NOT_SPECIFIED
    )
    with h.expect_db_error(conn, CHECK):  # explicit without quote
        _skill(conn, vid, evidence_quote=None)
    with h.expect_db_error(conn, CHECK):  # explicit without section
        _skill(conn, vid, evidence_section="  ")
    inferred = dict(provenance="inferred", evidence_quote=None, evidence_section=None, agent_note="Agent note: ...")
    with h.expect_db_error(conn, CHECK):  # inferred can't claim 'required'
        _skill(conn, vid, requirement_level="required", **inferred)
    with h.expect_db_error(conn, CHECK):  # inferred needs an agent note
        _skill(conn, vid, requirement_level="unclear", **{**inferred, "agent_note": None})
    with h.expect_db_error(conn, CHECK):  # inferred can't carry invented years
        _skill(conn, vid, requirement_level="unclear", years_explicit=5, **inferred)
    _skill(conn, vid, requirement_level="unclear", **inferred)


# ---- recipients, approvals, policy --------------------------------------------------------------


def test_recipient_requires_an_approved_change_recipient_approval(conn):
    for bad in (None, h.approval(conn, "change_recipient", "pending"), h.approval(conn, "change_policy")):
        # A missing approval is also rejected by the trigger (CHECK class) before NOT NULL is evaluated.
        with h.expect_db_error(conn, CHECK):
            conn.execute("INSERT INTO app.recipients (email, approval_id) VALUES ('a@example.com', %s)", (bad,))
    h.recipient(conn, "owner@example.com")


@pytest.mark.parametrize(
    "bad", ["a@example.com\r\nBcc: x@evil.test", "a@example.com, b@example.com", "no-at", "<a@example.com>"]
)
def test_recipient_address_format_blocks_header_injection(conn, bad):
    aid = h.approval(conn, "change_recipient")
    with h.expect_db_error(conn, CHECK):
        conn.execute("INSERT INTO app.recipients (email, approval_id) VALUES (%s, %s)", (bad, aid))


def test_recipient_address_cannot_be_edited(conn):
    rid = h.recipient(conn)
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.recipients SET email = 'attacker@example.com' WHERE id = %s", (rid,))
    conn.execute("UPDATE app.recipients SET is_active = false WHERE id = %s", (rid,))


def test_decided_approvals_are_attributed(conn):
    with h.expect_db_error(conn, CHECK):
        conn.execute(
            "INSERT INTO app.approvals (action_type, subject_ref, status, requested_by)"
            " VALUES ('other', 'x', 'approved', 'someone')"
        )


def test_filter_profile_needs_policy_approval_and_only_one_is_active(conn):
    def profile(name, active, approval_id):
        return conn.execute(
            "INSERT INTO app.filter_profiles (name, version, rules, is_active, approval_id, created_by)"
            " VALUES (%s, 1, '{}', %s, %s, 'op') RETURNING id",
            (name, active, approval_id),
        )

    with h.expect_db_error(conn, CHECK):
        profile("p0", False, h.approval(conn, "change_recipient"))
    profile("p1", True, h.approval(conn, "change_policy"))
    with h.expect_db_error(conn, UNIQUE):
        profile("p2", True, h.approval(conn, "change_policy"))


def test_filter_decisions_need_reasons_and_are_append_only(conn):
    cid = h.company(conn)
    jid = h.job(conn, h.source(conn, cid), cid)
    with h.expect_db_error(conn, CHECK):
        conn.execute(
            "INSERT INTO app.filter_decisions (job_id, decision, reasons) VALUES (%s, 'include', '[]')", (jid,)
        )
    conn.execute(
        "INSERT INTO app.filter_decisions (job_id, decision, reasons) VALUES (%s, 'include', '[\"no_filter_configured\"]')",
        (jid,),
    )
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.filter_decisions SET decision = 'exclude' WHERE job_id = %s", (jid,))


# ---- outbox / delivery / kill switch ------------------------------------------------------------


def test_outbox_idempotency_key_is_unique_and_long_enough(conn):
    rid = h.recipient(conn)
    h.outbox(conn, rid, key="job:1:recipient:abc:v1")
    with h.expect_db_error(conn, UNIQUE):
        h.outbox(conn, rid, key="job:1:recipient:abc:v1")
    with h.expect_db_error(conn, CHECK):
        h.outbox(conn, rid, key="short")


@pytest.mark.parametrize("subject", ["Hello\r\nBcc: x@evil.test", "Hello\nWorld", ""])
def test_outbox_subject_cannot_inject_headers(conn, subject):
    with h.expect_db_error(conn, CHECK):
        h.outbox(conn, h.recipient(conn), subject=subject)


def test_sent_is_only_representable_after_provider_acceptance(conn):
    oid = h.outbox(conn, h.recipient(conn))
    with h.expect_db_error(conn, CHECK):
        conn.execute("UPDATE app.outbox SET status = 'sent' WHERE id = %s", (oid,))
    with h.expect_db_error(conn, CHECK):
        conn.execute("UPDATE app.outbox SET status = 'sent', provider_message_id = 'm1' WHERE id = %s", (oid,))
    conn.execute(
        "UPDATE app.outbox SET status = 'sent', provider_message_id = 'm1', accepted_at = now() WHERE id = %s", (oid,)
    )


def test_attachment_filenames_are_safe(conn):
    cid = h.company(conn)
    vid = h.version(conn, h.job(conn, h.source(conn, cid), cid))
    oid = h.outbox(conn, h.recipient(conn))
    art = conn.execute(
        "INSERT INTO app.artifacts (kind, job_version_id, storage_uri, sha256, size_bytes)"
        " VALUES ('job_pdf', %s, 'file://artifacts/a.pdf', %s, 100) RETURNING id",
        (vid, "a" * 64),
    ).fetchone()[0]
    for bad in ("../../etc/passwd.pdf", "a/b.pdf", "x.exe", "", "a\r\nb.pdf"):
        with h.expect_db_error(conn, CHECK):
            conn.execute(
                "INSERT INTO app.outbox_items (outbox_id, artifact_id, filename) VALUES (%s, %s, %s)", (oid, art, bad)
            )
    conn.execute(
        "INSERT INTO app.outbox_items (outbox_id, artifact_id, filename) VALUES (%s, %s, 'Acme-123.pdf')", (oid, art)
    )


def test_one_pdf_per_job_version_and_digest_needs_no_version(conn):
    cid = h.company(conn)
    vid = h.version(conn, h.job(conn, h.source(conn, cid), cid))
    ins = "INSERT INTO app.artifacts (kind, job_version_id, storage_uri, sha256, size_bytes) VALUES (%s, %s, 'file://a.pdf', %s, 5)"
    conn.execute(ins, ("job_pdf", vid, "b" * 64))
    with h.expect_db_error(conn, UNIQUE):
        conn.execute(ins, ("job_pdf", vid, "c" * 64))
    with h.expect_db_error(conn, CHECK):
        conn.execute(ins, ("job_pdf", None, "d" * 64))
    conn.execute(ins, ("digest_pdf", None, "e" * 64))


def test_delivery_log_and_audit_log_are_append_only(conn):
    oid = h.outbox(conn, h.recipient(conn))
    conn.execute(
        "INSERT INTO app.delivery_log (outbox_id, attempt_no, outcome) VALUES (%s, 1, 'transient_error')", (oid,)
    )
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("DELETE FROM app.delivery_log WHERE outbox_id = %s", (oid,))
    conn.execute("INSERT INTO app.audit_log (actor, action, subject) VALUES ('t', 'x', 'y')")
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.audit_log SET actor = 'someone-else'")


def test_tool_calls_are_append_only(conn):
    rid = conn.execute("INSERT INTO app.agent_runs (role) VALUES ('supervisor') RETURNING id").fetchone()[0]
    conn.execute("INSERT INTO app.tool_calls (run_id, tool_name, outcome) VALUES (%s, 'delegate', 'ok')", (rid,))
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("DELETE FROM app.tool_calls WHERE run_id = %s", (rid,))


def test_kill_switch_blocks_sending_and_audits(conn):
    oid = h.outbox(conn, h.recipient(conn))
    assert conn.execute("SELECT app.kill_switch_engaged()").fetchone()[0] is False
    conn.execute("SELECT app.engage_kill_switch('test', 'tester')")
    assert conn.execute("SELECT app.kill_switch_engaged()").fetchone()[0] is True
    with h.expect_db_error(conn, APPEND_ONLY):
        conn.execute("UPDATE app.outbox SET status = 'sending' WHERE id = %s", (oid,))
    conn.execute("SELECT app.release_kill_switch('all clear', 'operator')")
    conn.execute("UPDATE app.outbox SET status = 'sending' WHERE id = %s", (oid,))
    actions = [r[0] for r in conn.execute("SELECT action FROM app.audit_log ORDER BY id")]
    assert actions[-2:] == ["kill_switch.engage", "kill_switch.release"]


def test_kill_switch_fails_closed_if_flag_row_is_missing(conn):
    conn.execute("DELETE FROM app.system_flags WHERE key = 'kill_switch'")
    assert conn.execute("SELECT app.kill_switch_engaged()").fetchone()[0] is True


def test_release_requires_a_named_actor(conn):
    with h.expect_db_error(conn, "22023"):
        conn.execute("SELECT app.release_kill_switch('x', '  ')")
