# Stage 1: Version and compatibility decision record

Date: 2026-11-28. Evidence levels used below:

- **V-install**: the exact version was installed by `uv sync` and the Stage 1 test suite passed against it.
- **V-page**: read from the vendor's own page in this session.
- **Unverified**: recalled from an earlier search whose result is no longer visible, or reasoned without a source. Re-check before relying on it.

## 1. Pinned stack

| Component | Constraint in `pyproject.toml` | Resolved version | Evidence |
|---|---|---|---|
| Python | `>=3.12,<3.14` | 3.13.18 (sandbox) | V-install |
| LangGraph | `>=1.2,<1.3` | 1.2.24 | V-install |
| langgraph-checkpoint-postgres | `>=3.2,<4` | 3.2.1 (with langgraph-checkpoint 4.3.2) | V-install |
| Psycopg 3 (+pool) | `>=3.2,<4` | 3.3.9 / pool 3.3.3 | V-install |
| Pydantic / pydantic-settings | `>=2.13,<3` / `>=2.6,<3` | 2.14.4 / 2.16.3 | V-install |
| SQLAlchemy (Alembic's engine only) | `>=2.0.40,<2.1` | 2.0.58 | V-install |
| Alembic | `>=1.14,<2` | 1.20.1 | V-install |
| httpx | `>=0.27,<1` | 0.29.0 | V-install |
| PostgreSQL (tests, sandbox) | n/a | 16.15 | V-install |
| PostgreSQL (production target) | 16, 17, 18 or 19 | n/a | V-page: postgresql.org/support/versioning lists 15 to 19 as supported (16 until Nov 2028) |

What the tests actually proved on these versions: the migration applies, rolls back (with the explicit
destructive flag) and re-applies; every constraint, trigger and role grant behaves as documented;
`PostgresSaver` persists graph state and a second connection (a simulated worker restart) reads it back,
with `LANGGRAPH_STRICT_MSGPACK=true`.

Not proven: behaviour on PostgreSQL 17/18/19 (only 16 was available here), `deploy/docker-compose.yml`
(no Docker daemon in the sandbox), and anything about a hosted platform.

## 2. Orchestration: LangGraph versus the smallest robust alternatives

The charter's default is LangGraph, and the Stage 1 smoke test shows the pinned release plus its Postgres
checkpointer work together. The comparison below is **my reasoning, not a verified benchmark**.

| Option | Fit | Cost |
|---|---|---|
| **LangGraph + Postgres checkpointer (chosen)** | Native stateful graphs, subgraphs per specialist, durable checkpoints, interrupt/resume for human approvals. Matches the supervisor/specialist shape directly. | Extra dependency surface and a fast-moving library; mitigated by the `<1.3` cap and strict msgpack. |
| Plain Python + our own Postgres state machine | Smallest dependency set. | We would re-build checkpointing, resume and approval pauses ourselves; more bespoke code to get wrong. |
| A general durable-workflow engine (e.g. Temporal) | Strong durability for long workflows. | A second infrastructure system to run for a single-owner product. Not evaluated against current docs. |

Decision **D-001**: LangGraph for the agent layer only. Scheduling, dedup, quotas, outbox and access control
stay in plain deterministic Python + SQL, as the charter requires. Reversible: agents talk to the system
through typed tools, so the orchestrator can be swapped without touching the data model.

## 3. Security-relevant compatibility notes

- `LANGGRAPH_STRICT_MSGPACK=true` is set in tests and **enforced by `assert_runtime_safety()` outside dev**.
  Reason: checkpoint payloads are deserialized on resume, so a compromised database must not be able to
  inject executable types. I applied this setting because LangGraph's checkpointer documentation recommends
  restricting deserialization; I did not re-read that page in this session, so re-confirm the exact variable
  name against the docs for your final pinned version before production (Unverified).
- Checkpoint tables live in `public` (created by `PostgresSaver.setup()`); application tables live in
  schema `app`. They are separate on purpose so restoring or pruning checkpoints never touches job data.

## 4. Discovery provider recommendation (not yet activated)

**Recommendation: Brave Search API, as the single web-search provider, disabled by default
(`JOBAGENT_SEARCH_PROVIDER=none`).**

V-page (api-dashboard.search.brave.com/documentation/pricing, read 2026-11-28):

- Search plan: $5.00 per 1,000 requests.
- Includes a free $5 credit every month (that is roughly 1,000 requests a month at the listed rate).
- Capacity: 50 requests per second.
- The plan is prepaid credits drawn down with use.

**Not stated on that page, so Unverified and blocking for activation:** whether a payment card is required,
attribution requirements, and any restriction on storing or caching results. The registry stores
`evidence_url` and notes derived from search results, so the storage terms matter. I will read Brave's
current terms in Stage 8 before enabling it, and you should approve that decision then.

Quota design that is already in the schema and config: `app.quota_usage` (per provider per day),
`JOBAGENT_SEARCH_MAX_REQUESTS_PER_DAY` (default 30) and `JOBAGENT_SEARCH_MONTHLY_BUDGET_USD` (default 0,
meaning no spend). Staying inside the free credit means about 30 searches a day at most.

**Fallback strategy (provider-independent, so discovery never depends on one vendor):**
1. Operator-supplied seed lists and manual company/source proposals (always available).
2. Public, permitted directories and registries read through the same URL policy (each one verified
   individually in Stage 8 before use).
3. A second search provider, chosen only after its docs, terms and pricing are verified. No second provider
   is named now because I could not verify one.

## 5. Source-access stance (affects Stage 3, not built yet)

I did not verify any ATS vendor's current public endpoint or terms in this session. Every connector in Stage 3
will be gated on reading that vendor's current documentation and terms first. Where no official endpoint or
feed exists, the source is recorded as `unsupported`; browser automation is only possible as
`access_method = 'browser'`, which the schema forces to `risk_level = 'high'` and which cannot be enabled
without an approved `enable_high_risk_source` approval.
