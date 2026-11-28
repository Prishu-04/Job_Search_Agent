# jobagent

Autonomous, multi-agent technology-industry job discovery (LangGraph + PostgreSQL). Built stage by stage;
see `docs/` for the decision record, architecture, decision register and the current acceptance checklist.

## Stage 1 quick start

```bash
uv sync                                   # create .venv and install pinned dependencies
cp .env.example .env                      # fill in locally; never commit; never paste secrets into chat
uv run pytest -m "not db"                 # pure-logic tests (no database needed)

# database tests need a throwaway Postgres whose database name ends in _test
export JOBAGENT_TEST_DATABASE_URL='postgresql://USER:PASSWORD@127.0.0.1:PORT/jobagent_test'
uv run pytest                             # everything, including migration, grants and checkpointer tests

# apply the schema to a real database
export JOBAGENT_DATABASE_URL='postgresql://...'
uv run alembic upgrade head
psql "$ADMIN_URL" -f deploy/db/roles.sql  # least-privilege group roles
```

Nothing in this repository starts an autonomous loop yet. The scheduler arrives in Stage 2.
