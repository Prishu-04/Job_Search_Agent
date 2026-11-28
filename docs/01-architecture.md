# Stage 1: Architecture, trust boundaries and guardrails

Status: design plus working database layer. **Nothing autonomous runs yet.** The scheduler arrives in Stage 2.

## 1. Shape of the system

```
                        ┌──────────────────────── deterministic services (no LLM) ────────────────────────┐
  systemd/container  →  │ scheduler/worker  ·  URL policy (SSRF)  ·  dedup & filters  ·  quota & budget    │
  (service-driven)      │ outbox sender  ·  PDF renderer  ·  kill switch  ·  approvals  ·  audit           │
                        └───────────────▲─────────────────────────────────────▲───────────────────────────┘
                                        │ typed tools (permission matrix)     │ SQL + constraints
              ┌─────────────────────────┴───────────┐                ┌────────┴─────────────────────────┐
              │ LangGraph supervisor + 7 specialists │                │ PostgreSQL: schema app (data),   │
              │ (propose, never promote)             │                │ public (LangGraph checkpoints)   │
              └──────────────────────────────────────┘                └──────────────────────────────────┘
```

Seven specialists: Company Discovery, Recruitment Source Discovery, Job Collection, Job Intelligence,
Verification/Deduplication, Reporting, Delivery. Each gets a typed `AgentTask`, a `Budget`
(tool calls, seconds, optional tokens and cost), and a `TraceContext` (trace id, run id, parent run,
cycle id). Contracts live in `src/jobagent/domain/agents.py`.

**Propose, then promote.** Discovery agents can only insert rows into `app.proposals`. A deterministic
verifier promotes a proposal into `companies` / `sources` after checks (domain identity, HTTPS, terms
status, risk level). An agent cannot enable a source, change a recipient or send mail, because those are
not tools (`PrivilegedAction` in `permissions.py`) and the database rejects them anyway.

## 2. Where each charter requirement is enforced

| Requirement | Enforced in code/DB | Test |
|---|---|---|
| Agents have narrow tools | `PERMISSIONS` matrix, default deny, privileged actions uncallable | `test_permissions.py` |
| Job text cannot steer anything | `JOB_INTELLIGENCE` holds only extraction tools: no network, no writes, no delivery | `test_untrusted_content_reader_...` |
| Recipient from config, never job content | `recipients` needs an approved `change_recipient` approval; address immutable; strict address regex | `test_recipient_*` |
| No header injection | CR/LF-free `outbox.subject`; single-address regex; safe attachment filename regex | `test_outbox_subject_...`, `test_attachment_filenames_...` |
| "Sent" only after provider acceptance | `sent_requires_acceptance` CHECK | `test_sent_is_only_representable_...` |
| No duplicate sends | `outbox.idempotency_key` UNIQUE; one PDF per job version | `test_outbox_idempotency_...` |
| Kill switch | `app.system_flags`; trigger blocks `sending`; fails closed; service can engage, only operator can release | `test_kill_switch_*`, `test_roles.py` |
| Human approval for risky actions | `approvals` + `assert_approved()`; no self-approval (service cannot set status) | `test_high_risk_source_...`, `test_service_runs_...` |
| Verify before activation | `enabled_requires_verified` CHECK; browser forces high risk | `test_source_cannot_be_enabled_...` |
| Dedup by stable ID, no title merging | `UNIQUE (source_id, source_job_id)`; cross-source relations are `job_links`, never row merges | `test_same_title_never_merges_...` |
| Source of truth preserved | `job_versions` append-only, verbatim `raw_description`; snippet flag | `test_job_versions_are_immutable` |
| Explicit vs inferred skills | CHECKs + Pydantic: inferred is always `unclear` with an agent note; explicit needs quote and section; `evidence_is_verbatim()` gate | `test_skill_evidence_rules`, `test_models.py` |
| Filters explainable and reversible | `filter_profiles` (approved, versioned, one active); `filter_decisions` append-only with mandatory reasons | `test_filter_*` |
| Auditable history | `audit_log`, `tool_calls`, `delivery_log`, `job_events` append-only | `test_*_append_only` |
| Least privilege | Four DB group roles in `deploy/db/roles.sql` | `test_roles.py` |
| Secrets safe | `SecretStr`, `safe_summary()`, JSON log redaction | `test_config.py`, `test_redaction.py` |
| Unsafe prod config refused | `assert_runtime_safety()` (strict msgpack, TLS to DB, https-only fetch) | `test_runtime_safety_*` |
| 06:00 to 00:00 IST window | `OperatingWindow` (pure, timezone-aware) | `test_window.py` |

## 3. Data model (28 tables in schema `app`)

- **Control plane:** `system_flags`, `audit_log`, `approvals`, `recipients`, `filter_profiles`
- **Registry:** `companies`, `company_aliases`, `sources`, `scan_cursors`, `scan_runs`
- **Agent runtime:** `cycles`, `agent_runs`, `tool_calls`, `proposals`, `agent_memory`, `operator_feedback`
- **Jobs:** `jobs`, `job_versions`, `job_links`, `job_events`, `job_skills`, `filter_decisions`
- **Delivery:** `artifacts`, `outbox`, `outbox_items`, `delivery_log`
- **Reliability:** `dead_letters`, `quota_usage`

Source leasing columns (`lease_owner`, `lease_expires_at`), `next_poll_at` and `scan_cursors` give Stage 2 a
restart-safe scheduler without Redis. Redis or a queue is **not justified yet**: one Postgres plus
row leases (`SELECT ... FOR UPDATE SKIP LOCKED`) covers the expected load. Revisit if measured polling
throughput says otherwise.

## 4. Trust boundaries

1. **Untrusted:** job text, web pages, API responses, alert emails, attachments. Reach only
   `JOB_INTELLIGENCE` (no side effects) and the deterministic parsers.
2. **Semi-trusted:** agent output. Treated as a proposal; validated by Pydantic, the evidence gate and the
   database constraints before it counts.
3. **Trusted:** deterministic services, the operator, and the database constraints.

Known limit: a prompt-injected extraction can still produce a *wrong* skill list. The defences are that it
cannot act, every explicit claim needs a quote that must appear verbatim in the source text, and inferred
items are labelled as agent notes. They reduce harm; they do not guarantee correctness.

## 5. Deployment direction (decided in Stage 2, not now)

Long-running worker container(s) plus a small admin CLI (diagnostics only), against managed PostgreSQL with
TLS. Local PDFs first, S3-compatible object storage when needed. GitHub Actions is CI/CD only.
No hosting provider has been verified or chosen; see D-003.

## 6. Kill switch and recovery (design, with the DB half already built)

- **Engage** (any time): `SELECT app.engage_kill_switch('reason', 'who')`, or `JOBAGENT_HARD_STOP=true`
  at start-up. Workers must check `app.kill_switch_engaged()` before every cycle, scan and send
  (Stage 2 wires this). The database already refuses to move any outbox row to `sending`.
- **Release:** only the `app_operator` role, with a named actor and reason, audited.
- **Recovery:** engage, take a backup, fix, release; in-flight outbox rows with expired leases are
  re-queued by the sender (Stage 7). Migration downgrade of `0001` is blocked unless
  `JOBAGENT_ALLOW_DESTRUCTIVE_DOWNGRADE=1`.
