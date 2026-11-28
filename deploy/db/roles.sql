-- Least-privilege group roles for the 'app' schema. Idempotent. Run as the schema owner / a
-- superuser AFTER `alembic upgrade head`:   psql "$ADMIN_URL" -f deploy/db/roles.sql
--
-- These are NOLOGIN group roles. Create one LOGIN role per process and add it to a group, e.g.
--   CREATE ROLE svc_worker LOGIN PASSWORD :'pw' IN ROLE app_service;     -- password from your secret manager
-- so credentials never appear in this repository.
--
--   app_readonly : dashboards, exports
--   app_agent    : tools executed on behalf of LLM agents. Can read the registry, can only INSERT
--                  proposals / tool-call audit rows / its own memory. Cannot touch sources, recipients,
--                  outbox, approvals, system flags.
--   app_service  : deterministic workers (scheduler, collector, outbox sender). Full DML on
--                  operational tables, append-only elsewhere, no DELETE anywhere, cannot decide
--                  approvals, cannot change recipients or filter profiles, can ENGAGE (not release)
--                  the kill switch.
--   app_operator : human/admin actions: decide approvals, add recipients and filter profiles,
--                  release the kill switch.

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['app_readonly', 'app_agent', 'app_service', 'app_operator'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA app FROM PUBLIC, app_readonly, app_agent, app_service, app_operator;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA app FROM PUBLIC, app_readonly, app_agent, app_service, app_operator;
REVOKE ALL ON SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app TO app_readonly, app_agent, app_service, app_operator;

-- readonly
GRANT SELECT ON ALL TABLES IN SCHEMA app TO app_readonly, app_operator;

-- agent
GRANT SELECT ON app.companies, app.company_aliases, app.sources, app.jobs, app.job_versions,
                app.job_events, app.job_skills, app.job_links, app.filter_profiles,
                app.filter_decisions, app.scan_runs, app.agent_memory, app.operator_feedback,
                app.proposals, app.dead_letters TO app_agent;
GRANT INSERT ON app.proposals, app.tool_calls TO app_agent;
GRANT INSERT, UPDATE ON app.agent_memory TO app_agent;
GRANT USAGE ON SEQUENCE app.tool_calls_id_seq TO app_agent;

-- service
GRANT SELECT, INSERT, UPDATE ON app.companies, app.sources, app.scan_cursors, app.scan_runs,
                app.cycles, app.jobs, app.artifacts, app.outbox, app.agent_runs, app.proposals,
                app.quota_usage, app.agent_memory TO app_service;
GRANT SELECT, INSERT ON app.company_aliases, app.job_links, app.outbox_items, app.dead_letters,
                app.operator_feedback TO app_service;
GRANT SELECT, INSERT ON app.job_versions, app.job_events, app.job_skills, app.filter_decisions,
                app.delivery_log, app.tool_calls, app.audit_log TO app_service;
-- The service may REQUEST an approval but can never set status/decided_by (no self-approval).
GRANT SELECT ON app.approvals TO app_service;
GRANT INSERT (action_type, subject_ref, payload, requested_by, expires_at) ON app.approvals TO app_service;
GRANT UPDATE (resolved_at, resolved_by) ON app.dead_letters TO app_service;
GRANT SELECT ON app.recipients, app.filter_profiles, app.system_flags TO app_service;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO app_service;
GRANT EXECUTE ON FUNCTION app.kill_switch_engaged() TO app_service, app_agent, app_operator;
GRANT EXECUTE ON FUNCTION app.engage_kill_switch(text, text) TO app_service, app_operator;

-- operator
GRANT UPDATE (status, decided_by, decided_at) ON app.approvals TO app_operator;
GRANT INSERT ON app.approvals, app.audit_log, app.operator_feedback TO app_operator;
GRANT INSERT ON app.recipients, app.filter_profiles TO app_operator;
GRANT UPDATE (is_active) ON app.recipients TO app_operator;
GRANT UPDATE (is_active) ON app.filter_profiles TO app_operator;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO app_operator;
GRANT EXECUTE ON FUNCTION app.release_kill_switch(text, text) TO app_operator;
