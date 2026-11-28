# Decision register

Every default is a **placeholder** unless the "Confirmed" column says otherwise. All are reversible.

| ID | Decision | Default chosen | Confirmed by owner? | How to reverse |
|---|---|---|---|---|
| D-001 | Orchestrator | LangGraph, agent layer only | No (charter default) | Swap behind typed tools; data model unaffected |
| D-002 | Database | PostgreSQL (tested on 16; 16 to 19 are supported per postgresql.org) | No | n/a; schema is Postgres-specific by design |
| D-003 | Hosting / scheduler runtime | **Open.** Tentative: long-running worker container with Postgres leases | **Needed before Stage 2** | Scheduler logic is in our code, not the host |
| D-004 | Timezone and window | Asia/Kolkata, 06:00 to 00:00 | From charter | `JOBAGENT_TIMEZONE`, `JOBAGENT_WINDOW_*` |
| D-005 | Poll interval and catch-up | 12 min default (60 s to 24 h allowed per source); 30 min overlap | No | Config, and per source in `sources.polling_interval_seconds` |
| D-006 | Job scope | No geography/role/seniority filter; keep and report everything with a recorded reason | From charter | Approve a `filter_profiles` row |
| D-007 | SQLAlchemy | Capped below 2.1 because only Alembic uses it | No | Re-test and widen the cap |
| D-008 | Search provider | Brave Search API recommended, **disabled** (`none`) until terms are read | **No; needs approval in Stage 8** | `JOBAGENT_SEARCH_PROVIDER` |
| D-009 | LLM provider and model names | **Not chosen.** No defaults in config on purpose | **Needed before Stage 5/8** | Config only |
| D-010 | Email provider and attachment limit | **Not chosen.** `max_attachment_bytes` default 10 MB is a placeholder | **Needed before Stage 7** | Config |
| D-011 | Artifact storage | Local directory first; S3-compatible later | No | `JOBAGENT_ARTIFACT_STORE` |
| D-012 | Recipient | From `JOBAGENT_OWNER_RECIPIENT_EMAIL`, activation needs an approval row | Owner supplies address | Deactivate and add a new approved recipient |
| D-013 | Agent write model | Agents only insert proposals; deterministic promotion | From charter | n/a |
| D-014 | Checkpoint deserialization | Strict msgpack required outside dev | No | Remove check (not advised) |
| D-015 | Queue/Redis | Not used; Postgres row leases | No | Add when measured load justifies |
| D-016 | Migration style | SQL-first via Alembic; no ORM models | No | n/a |

## Questions that will block later stages (not Stage 1)

- Hosting choice and budget ceiling (D-003), before Stage 2 is concrete.
- LLM provider and models (D-009), before Stage 5.
- Email provider (D-010), before Stage 7.
- Your geography, role families, seniority, work-mode, keywords and exclusions. Until supplied, nothing
  is excluded (D-006).
