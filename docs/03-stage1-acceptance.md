# Stage 1 acceptance checklist

Run these yourself; I only report what I ran in my sandbox. Tick each box, then reply "Stage 1 approved"
(or list what failed). I will not start Stage 2 before that.

## A. Reproduce on your machine

Prerequisites: Python 3.12 or 3.13, `uv`, and a throwaway PostgreSQL you can create a `*_test` database on
(do not point tests at a database that holds real data: the test setup drops schema `app`).

```bash
cd job-agent
uv sync
uv run pytest -m "not db"                                   # expect: 151 passed, 80 deselected
export JOBAGENT_TEST_DATABASE_URL='postgresql://USER:PASSWORD@HOST:PORT/jobagent_test'   # set locally; do not paste it anywhere
uv run pytest                                               # expect: 231 passed
uv run ruff check src tests migrations && uv run ruff format --check src tests migrations
```

- [ ] A1. Non-database tests pass (151 in my run).
- [ ] A2. Full suite passes against your PostgreSQL (231 in my run on PostgreSQL 16.15).
- [ ] A3. Lint and format checks are clean.
- [ ] A4. Migration round trip on a scratch database: `alembic upgrade head`, then
      `JOBAGENT_ALLOW_DESTRUCTIVE_DOWNGRADE=1 alembic downgrade base`, then `upgrade head` again;
      downgrade without the flag must be refused. (I saw 28 tables in `app` after the round trip.)
- [ ] A5. `deploy/db/roles.sql` applies twice without error (idempotent).
- [ ] A6. (Optional) `deploy/docker-compose.yml` starts. **I could not run this**; confirm the
      `postgres:18` tag exists on Docker Hub first.

## B. Review the design (decisions only you can make)

- [ ] B1. Agents may only *propose*; promotion, recipients, policy, source enablement and sending are
      deterministic or human-approved (`docs/01-architecture.md` §1 to §2).
- [ ] B2. Permission matrix in `src/jobagent/domain/permissions.py` is acceptable, especially that
      `JOB_INTELLIGENCE` has no network or write tools.
- [ ] B3. Defaults in `docs/02-decision-register.md` are acceptable, or tell me which to change.
- [ ] B4. Brave Search is acceptable as the *tentative* provider, knowing its card, attribution and
      storage terms are unverified and it stays disabled until Stage 8.
- [ ] B5. You have chosen, or will choose before Stage 2, hosting (D-003).

## C. Known gaps (not defects, but you should know)

- Only PostgreSQL 16 was exercised; 17 to 19 are untested.
- Docker Compose, any hosted platform, ATS endpoints, email delivery and LLM calls are untested because
  none exist yet.
- Some version evidence is "Unverified" in `docs/00-decision-record.md` (the PyPI pages were not
  reachable this session, and one LangGraph security setting name should be re-checked).
- No scheduler, connector, PDF or email code exists. Nothing runs autonomously.
