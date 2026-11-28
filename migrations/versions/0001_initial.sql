-- =====================================================================================
-- jobagent 0001: initial schema
-- Principles
--   * Agents PROPOSE (app.proposals); deterministic services VALIDATE and PROMOTE.
--   * Guardrails live in the database (CHECKs, triggers, append-only tables), so a buggy or
--     manipulated agent cannot bypass them.
--   * Everything is schema-qualified; nothing depends on search_path.
-- =====================================================================================

CREATE SCHEMA IF NOT EXISTS app;

-- ---------- generic trigger helpers ------------------------------------------------------------

CREATE FUNCTION app.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE FUNCTION app.forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: table is append-only', TG_OP, TG_TABLE_NAME
        USING ERRCODE = '55000';
END $$;

-- ---------- control plane: kill switch, audit, approvals ---------------------------------------

CREATE TABLE app.system_flags (
    key         text PRIMARY KEY,
    value       jsonb       NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  text        NOT NULL DEFAULT 'migration'
);
INSERT INTO app.system_flags (key, value) VALUES ('kill_switch', '{"engaged": false}'::jsonb);

CREATE TABLE app.audit_log (
    id      bigserial PRIMARY KEY,
    at      timestamptz NOT NULL DEFAULT now(),
    actor   text        NOT NULL,
    action  text        NOT NULL,
    subject text        NOT NULL,
    detail  jsonb       NOT NULL DEFAULT '{}'::jsonb
);
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON app.audit_log
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

-- Fail closed: a missing flag row counts as "engaged".
CREATE FUNCTION app.kill_switch_engaged() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        (SELECT (value ->> 'engaged')::boolean FROM app.system_flags WHERE key = 'kill_switch'),
        true)
$$;

-- Anyone allowed to call this (service, operator) can ENGAGE the kill switch.
CREATE FUNCTION app.engage_kill_switch(p_reason text, p_actor text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, app AS $$
BEGIN
    UPDATE app.system_flags
       SET value = jsonb_build_object('engaged', true, 'reason', p_reason, 'at', now()),
           updated_at = now(), updated_by = p_actor
     WHERE key = 'kill_switch';
    INSERT INTO app.audit_log (actor, action, subject, detail)
    VALUES (p_actor, 'kill_switch.engage', 'system', jsonb_build_object('reason', p_reason));
END $$;

-- Only the operator role is granted this one (see deploy/db/roles.sql).
CREATE FUNCTION app.release_kill_switch(p_reason text, p_actor text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, app AS $$
BEGIN
    IF p_actor IS NULL OR btrim(p_actor) = '' THEN
        RAISE EXCEPTION 'release requires a named actor' USING ERRCODE = '22023';
    END IF;
    UPDATE app.system_flags
       SET value = jsonb_build_object('engaged', false, 'released_reason', p_reason, 'at', now()),
           updated_at = now(), updated_by = p_actor
     WHERE key = 'kill_switch';
    INSERT INTO app.audit_log (actor, action, subject, detail)
    VALUES (p_actor, 'kill_switch.release', 'system', jsonb_build_object('reason', p_reason));
END $$;

REVOKE ALL ON FUNCTION app.engage_kill_switch(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app.release_kill_switch(text, text) FROM PUBLIC;

CREATE TABLE app.approvals (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    action_type  text        NOT NULL
        CHECK (action_type IN ('enable_high_risk_source', 'change_recipient', 'change_policy', 'other')),
    subject_ref  text        NOT NULL,
    payload      jsonb       NOT NULL DEFAULT '{}'::jsonb,
    status       text        NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    requested_by text        NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    decided_by   text,
    decided_at   timestamptz,
    expires_at   timestamptz,
    CONSTRAINT decision_is_attributed CHECK (
        status IN ('pending', 'expired') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL))
);

CREATE FUNCTION app.assert_approved(p_approval uuid, p_action text) RETURNS void
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF p_approval IS NULL THEN
        RAISE EXCEPTION 'approval required for %', p_action USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM app.approvals a
         WHERE a.id = p_approval AND a.action_type = p_action AND a.status = 'approved'
           AND (a.expires_at IS NULL OR a.expires_at > now())) THEN
        RAISE EXCEPTION 'no valid approved approval of type % with that id', p_action
            USING ERRCODE = '23514';
    END IF;
END $$;

CREATE FUNCTION app.require_approval() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM app.assert_approved(NULLIF(to_jsonb(NEW) ->> 'approval_id', '')::uuid, TG_ARGV[0]);
    RETURN NEW;
END $$;

-- ---------- delivery recipients (owner-configured, never from job content) ---------------------

CREATE TABLE app.recipients (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email       text        NOT NULL
        CHECK (email ~ '^[A-Za-z0-9._%+''-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' AND length(email) <= 254),
    label       text,
    is_active   boolean     NOT NULL DEFAULT true,
    approval_id uuid        NOT NULL REFERENCES app.approvals (id),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX recipients_email_unique ON app.recipients (lower(email));
CREATE TRIGGER recipients_require_approval BEFORE INSERT ON app.recipients
    FOR EACH ROW EXECUTE FUNCTION app.require_approval('change_recipient');

CREATE FUNCTION app.recipients_immutable_address() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.email IS DISTINCT FROM OLD.email OR NEW.approval_id IS DISTINCT FROM OLD.approval_id THEN
        RAISE EXCEPTION 'recipient address cannot be edited; deactivate and add a new approved one'
            USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER recipients_immutable BEFORE UPDATE ON app.recipients
    FOR EACH ROW EXECUTE FUNCTION app.recipients_immutable_address();

-- ---------- company registry -------------------------------------------------------------------

CREATE TABLE app.companies (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name      text        NOT NULL CHECK (length(btrim(canonical_name)) BETWEEN 1 AND 300),
    official_domain     text        NOT NULL
        CHECK (official_domain ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'
               AND length(official_domain) <= 253),
    industry_category   text,
    countries           text[]      NOT NULL DEFAULT '{}',
    evidence_url        text        NOT NULL CHECK (evidence_url ~ '^https?://[^\s/@?#]+([/?#][^\s]*)?$'),
    discovered_at       timestamptz NOT NULL DEFAULT now(),
    discovered_by       text,
    verification_status text        NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('unverified', 'verified', 'rejected', 'needs_review')),
    verified_at         timestamptz,
    confidence          numeric(3, 2) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    notes               text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT companies_domain_unique UNIQUE (official_domain),
    CONSTRAINT verified_has_timestamp CHECK (verification_status <> 'verified' OR verified_at IS NOT NULL)
);
CREATE INDEX companies_name_idx ON app.companies (lower(canonical_name));
CREATE TRIGGER companies_touch BEFORE UPDATE ON app.companies
    FOR EACH ROW EXECUTE FUNCTION app.touch_updated_at();

CREATE TABLE app.company_aliases (
    company_id uuid NOT NULL REFERENCES app.companies (id),
    alias      text NOT NULL CHECK (length(btrim(alias)) BETWEEN 1 AND 300),
    PRIMARY KEY (company_id, alias)
);
CREATE INDEX company_aliases_lower_idx ON app.company_aliases (lower(alias));

-- ---------- agent runs, audit of tool calls, proposals -----------------------------------------

CREATE TABLE app.cycles (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind        text        NOT NULL CHECK (kind IN ('catchup', 'routine', 'manual_diagnostic')),
    window_date date        NOT NULL,
    status      text        NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'completed', 'completed_with_errors', 'aborted', 'killed')),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    summary     jsonb       NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE app.agent_runs (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- also the trace/run id
    parent_run_id uuid REFERENCES app.agent_runs (id),
    cycle_id      uuid REFERENCES app.cycles (id),
    role          text        NOT NULL CHECK (role IN (
        'supervisor', 'company_discovery', 'source_discovery', 'job_collection',
        'job_intelligence', 'verification', 'reporting', 'delivery')),
    status        text        NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed', 'cancelled', 'budget_exceeded', 'killed')),
    budget        jsonb       NOT NULL DEFAULT '{}'::jsonb,
    usage         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    input_summary jsonb       NOT NULL DEFAULT '{}'::jsonb,
    output_summary jsonb      NOT NULL DEFAULT '{}'::jsonb,
    error         text,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);
CREATE INDEX agent_runs_cycle_idx ON app.agent_runs (cycle_id, role);

CREATE TABLE app.tool_calls (
    id            bigserial PRIMARY KEY,
    run_id        uuid        NOT NULL REFERENCES app.agent_runs (id),
    tool_name     text        NOT NULL,
    args_redacted jsonb       NOT NULL DEFAULT '{}'::jsonb,
    outcome       text        NOT NULL CHECK (outcome IN ('ok', 'error', 'denied', 'budget_exceeded')),
    error         text,
    duration_ms   integer     CHECK (duration_ms >= 0),
    at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX tool_calls_run_idx ON app.tool_calls (run_id, id);
CREATE TRIGGER tool_calls_append_only BEFORE UPDATE OR DELETE ON app.tool_calls
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

CREATE TABLE app.proposals (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind            text        NOT NULL CHECK (kind IN ('company', 'source')),
    payload         jsonb       NOT NULL,
    proposed_by_run uuid REFERENCES app.agent_runs (id),
    status          text        NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'rejected', 'needs_approval')),
    decision_reason text,
    decided_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX proposals_status_idx ON app.proposals (status, created_at);

-- ---------- recruitment sources ----------------------------------------------------------------

CREATE TABLE app.sources (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          uuid        NOT NULL REFERENCES app.companies (id),
    careers_url         text        NOT NULL CHECK (careers_url ~ '^https://[^\s/@?#]+([/?#][^\s]*)?$'),
    ats_vendor          text        NOT NULL DEFAULT 'unknown' CHECK (ats_vendor IN (
        'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters', 'icims', 'oracle_taleo',
        'sap_successfactors', 'workable', 'bamboohr', 'custom', 'unknown')),
    access_method       text        NOT NULL CHECK (access_method IN (
        'public_ats_api', 'official_feed', 'documented_api', 'aggregator_api',
        'alert_email', 'career_page_html', 'browser')),
    endpoint_url        text        CHECK (endpoint_url IS NULL
                                           OR endpoint_url ~ '^https://[^\s/@?#]+([/?#][^\s]*)?$'),
    status              text        NOT NULL DEFAULT 'candidate' CHECK (status IN (
        'candidate', 'verified', 'enabled', 'paused', 'unsupported', 'prohibited', 'error')),
    verification_status text        NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('unverified', 'verified', 'rejected', 'needs_review')),
    verified_at         timestamptz,
    risk_level          text        NOT NULL DEFAULT 'low' CHECK (risk_level IN ('low', 'high')),
    approval_id         uuid        REFERENCES app.approvals (id),
    terms_url           text,
    terms_checked_at    timestamptz,
    compliance_notes    text,
    polling_interval_seconds integer NOT NULL DEFAULT 720
        CHECK (polling_interval_seconds BETWEEN 60 AND 86400),
    next_poll_at        timestamptz,
    last_attempt_at     timestamptz,
    last_success_at     timestamptz,
    last_error          text,
    last_error_at       timestamptz,
    consecutive_failures integer    NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    lease_owner         text,
    lease_expires_at    timestamptz,
    coverage_notes      text,
    next_review_at      timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT enabled_requires_verified CHECK (
        status <> 'enabled' OR (verification_status = 'verified' AND verified_at IS NOT NULL)),
    CONSTRAINT browser_is_high_risk CHECK (access_method <> 'browser' OR risk_level = 'high')
);
CREATE UNIQUE INDEX sources_unique_endpoint
    ON app.sources (company_id, access_method, COALESCE(endpoint_url, careers_url));
CREATE INDEX sources_due_idx ON app.sources (next_poll_at) WHERE status = 'enabled';
CREATE TRIGGER sources_touch BEFORE UPDATE ON app.sources
    FOR EACH ROW EXECUTE FUNCTION app.touch_updated_at();

CREATE FUNCTION app.sources_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'enabled' AND NEW.risk_level = 'high' THEN
        PERFORM app.assert_approved(NEW.approval_id, 'enable_high_risk_source');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER sources_guard_trg BEFORE INSERT OR UPDATE ON app.sources
    FOR EACH ROW EXECUTE FUNCTION app.sources_guard();

CREATE TABLE app.scan_cursors (
    source_id       uuid PRIMARY KEY REFERENCES app.sources (id),
    cursor          jsonb       NOT NULL DEFAULT '{}'::jsonb,
    last_success_at timestamptz,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE app.scan_runs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id   uuid        NOT NULL REFERENCES app.sources (id),
    cycle_id    uuid REFERENCES app.cycles (id),
    trace_id    uuid,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    outcome     text        CHECK (outcome IN ('success', 'partial', 'failed', 'skipped_quota',
                                               'skipped_window', 'skipped_kill_switch')),
    jobs_seen   integer     CHECK (jobs_seen >= 0),
    http_status integer,
    error       text
);
CREATE INDEX scan_runs_source_idx ON app.scan_runs (source_id, started_at DESC);

-- ---------- jobs, versions, events -------------------------------------------------------------

CREATE TABLE app.jobs (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id           uuid        NOT NULL REFERENCES app.sources (id),
    company_id          uuid        NOT NULL REFERENCES app.companies (id),
    source_job_id       text        NOT NULL CHECK (length(source_job_id) BETWEEN 1 AND 500),
    requisition_id      text,
    title               text        NOT NULL CHECK (length(btrim(title)) > 0),
    normalized_title    text        NOT NULL,
    location_raw        text,
    normalized_location text,
    country             text,
    work_mode           text        CHECK (work_mode IN ('remote', 'hybrid', 'onsite')),
    employment_type     text,
    seniority           text,
    source_url          text        NOT NULL CHECK (source_url ~ '^https?://[^\s/@?#]+([/?#][^\s]*)?$'),
    apply_url           text        CHECK (apply_url IS NULL
                                           OR apply_url ~ '^https?://[^\s/@?#]+([/?#][^\s]*)?$'),
    status              text        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    first_seen_at       timestamptz NOT NULL DEFAULT now(),
    last_seen_at        timestamptz NOT NULL DEFAULT now(),
    published_at        timestamptz,
    source_updated_at   timestamptz,
    closed_at           timestamptz,
    current_version_id  uuid,
    content_hash        text        CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    -- Deduplication step 1: stable source job id. Titles never merge distinct requisitions.
    CONSTRAINT jobs_source_job_unique UNIQUE (source_id, source_job_id),
    CONSTRAINT closed_has_timestamp CHECK (status <> 'closed' OR closed_at IS NOT NULL)
);
CREATE INDEX jobs_company_title_idx ON app.jobs (company_id, normalized_title);
CREATE INDEX jobs_status_seen_idx ON app.jobs (status, last_seen_at DESC);
CREATE TRIGGER jobs_touch BEFORE UPDATE ON app.jobs
    FOR EACH ROW EXECUTE FUNCTION app.touch_updated_at();

CREATE TABLE app.job_versions (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id                   uuid        NOT NULL REFERENCES app.jobs (id),
    version_no               integer     NOT NULL CHECK (version_no >= 1),
    retrieved_at             timestamptz NOT NULL,
    source_url               text        NOT NULL,
    content_hash             text        NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    description_completeness text        NOT NULL CHECK (description_completeness IN ('complete', 'snippet_only')),
    raw_description          text        NOT NULL CHECK (length(raw_description) > 0),  -- verbatim
    structured               jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at               timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT job_versions_no_unique UNIQUE (job_id, version_no),
    CONSTRAINT job_versions_hash_unique UNIQUE (job_id, content_hash)
);
-- The source-of-truth text can never be edited or removed after capture.
CREATE TRIGGER job_versions_append_only BEFORE UPDATE OR DELETE ON app.job_versions
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

ALTER TABLE app.jobs
    ADD CONSTRAINT jobs_current_version_fk FOREIGN KEY (current_version_id)
    REFERENCES app.job_versions (id) DEFERRABLE INITIALLY DEFERRED;

-- Deduplication step 2: cautious cross-source LINKS (never row merges).
CREATE TABLE app.job_links (
    job_id           uuid        NOT NULL REFERENCES app.jobs (id),
    duplicate_of_id  uuid        NOT NULL REFERENCES app.jobs (id),
    method           text        NOT NULL CHECK (method IN ('requisition_id', 'apply_url', 'content_hash', 'operator')),
    confidence       numeric(3, 2) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    decided_by       text        NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, duplicate_of_id),
    CHECK (job_id <> duplicate_of_id)
);

CREATE TABLE app.job_events (
    id             bigserial PRIMARY KEY,
    job_id         uuid        NOT NULL REFERENCES app.jobs (id),
    version_id     uuid REFERENCES app.job_versions (id),
    cycle_id       uuid REFERENCES app.cycles (id),
    event_type     text        NOT NULL CHECK (event_type IN ('new', 'updated', 'reposted', 'closed', 'unchanged')),
    changed_fields jsonb       NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(changed_fields) = 'array'),
    material       boolean     NOT NULL DEFAULT false,
    occurred_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT updated_lists_changes CHECK (event_type <> 'updated' OR jsonb_array_length(changed_fields) > 0)
);
CREATE INDEX job_events_job_idx ON app.job_events (job_id, id);
CREATE TRIGGER job_events_append_only BEFORE UPDATE OR DELETE ON app.job_events
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

-- ---------- skill evidence ---------------------------------------------------------------------

CREATE TABLE app.job_skills (
    id                 bigserial PRIMARY KEY,
    job_version_id     uuid        NOT NULL REFERENCES app.job_versions (id),
    name               text        NOT NULL CHECK (length(btrim(name)) > 0),
    category           text        NOT NULL CHECK (category IN (
        'programming_language', 'backend_framework_runtime', 'api_design', 'architecture',
        'database_storage', 'ai_ml', 'genai_llm', 'mlops', 'frontend', 'mobile', 'cloud',
        'networking_iam_infra', 'devops_cicd', 'observability', 'messaging_streaming',
        'data_engineering', 'testing_quality', 'security_practice', 'developer_tools',
        'domain_tool', 'other')),
    requirement_level  text        NOT NULL CHECK (requirement_level IN (
        'required', 'preferred', 'bonus', 'mentioned', 'unclear')),
    years_explicit     smallint    CHECK (years_explicit BETWEEN 0 AND 60),
    proficiency_explicit text,
    usage_description  text        NOT NULL DEFAULT 'Usage detail not specified in the posting',
    evidence_quote     text,
    evidence_section   text,
    provenance         text        NOT NULL CHECK (provenance IN ('explicit', 'inferred')),
    confidence         numeric(3, 2) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    agent_note         text,
    CONSTRAINT explicit_needs_evidence CHECK (
        provenance <> 'explicit' OR (
            evidence_quote IS NOT NULL AND length(btrim(evidence_quote)) > 0
            AND evidence_section IS NOT NULL AND length(btrim(evidence_section)) > 0)),
    -- An inferred item can never present as an employer requirement.
    CONSTRAINT inferred_never_requirement CHECK (
        provenance <> 'inferred' OR (
            requirement_level = 'unclear'
            AND agent_note IS NOT NULL AND length(btrim(agent_note)) > 0
            AND years_explicit IS NULL AND proficiency_explicit IS NULL))
);
CREATE INDEX job_skills_version_idx ON app.job_skills (job_version_id);

-- ---------- filters (configurable, explainable, reversible) ------------------------------------

CREATE TABLE app.filter_profiles (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text        NOT NULL,
    version     integer     NOT NULL CHECK (version >= 1),
    rules       jsonb       NOT NULL,
    is_active   boolean     NOT NULL DEFAULT false,
    approval_id uuid        NOT NULL REFERENCES app.approvals (id),
    created_by  text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (name, version)
);
CREATE UNIQUE INDEX filter_profiles_one_active ON app.filter_profiles ((true)) WHERE is_active;
CREATE TRIGGER filter_profiles_require_approval BEFORE INSERT ON app.filter_profiles
    FOR EACH ROW EXECUTE FUNCTION app.require_approval('change_policy');

CREATE TABLE app.filter_decisions (
    id         bigserial PRIMARY KEY,
    job_id     uuid        NOT NULL REFERENCES app.jobs (id),
    profile_id uuid REFERENCES app.filter_profiles (id),     -- NULL = no filter configured
    decision   text        NOT NULL CHECK (decision IN ('include', 'exclude')),
    reasons    jsonb       NOT NULL CHECK (jsonb_typeof(reasons) = 'array' AND jsonb_array_length(reasons) > 0),
    decided_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX filter_decisions_job_idx ON app.filter_decisions (job_id, id DESC);
CREATE TRIGGER filter_decisions_append_only BEFORE UPDATE OR DELETE ON app.filter_decisions
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

-- ---------- artifacts, outbox, delivery --------------------------------------------------------

CREATE TABLE app.artifacts (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind           text        NOT NULL CHECK (kind IN ('job_pdf', 'digest_pdf')),
    job_version_id uuid REFERENCES app.job_versions (id),
    storage_uri    text        NOT NULL CHECK (storage_uri ~ '^(s3|file)://[^\s]+$'),
    sha256         text        NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes     bigint      NOT NULL CHECK (size_bytes > 0),
    page_count     integer     CHECK (page_count > 0),
    generated_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT job_pdf_has_version CHECK (kind = 'digest_pdf' OR job_version_id IS NOT NULL)
);
CREATE UNIQUE INDEX artifacts_one_pdf_per_version ON app.artifacts (job_version_id) WHERE kind = 'job_pdf';

CREATE TABLE app.outbox (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key     text        NOT NULL UNIQUE CHECK (length(idempotency_key) BETWEEN 16 AND 200),
    recipient_id        uuid        NOT NULL REFERENCES app.recipients (id),
    kind                text        NOT NULL CHECK (kind IN ('job_pdf', 'digest', 'update_alert')),
    -- Header-injection guard: no CR/LF in anything that becomes a header.
    subject             text        NOT NULL CHECK (subject !~ '[\r\n]' AND length(subject) BETWEEN 1 AND 300),
    body_text           text        NOT NULL,
    part_no             integer     NOT NULL DEFAULT 1,
    part_count          integer     NOT NULL DEFAULT 1,
    status              text        NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'dead')),
    attempts            integer     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts        integer     NOT NULL DEFAULT 8 CHECK (max_attempts > 0),
    next_attempt_at     timestamptz NOT NULL DEFAULT now(),
    lease_owner         text,
    lease_expires_at    timestamptz,
    provider_message_id text,
    accepted_at         timestamptz,
    last_error          text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT part_in_range CHECK (part_no BETWEEN 1 AND part_count),
    -- "Sent" is only representable after the provider has accepted the message.
    CONSTRAINT sent_requires_acceptance CHECK (
        status <> 'sent' OR (provider_message_id IS NOT NULL AND accepted_at IS NOT NULL))
);
CREATE INDEX outbox_due_idx ON app.outbox (next_attempt_at) WHERE status IN ('pending', 'failed');
CREATE TRIGGER outbox_touch BEFORE UPDATE ON app.outbox
    FOR EACH ROW EXECUTE FUNCTION app.touch_updated_at();

-- No send may start while the kill switch is engaged, regardless of which code path tries.
CREATE FUNCTION app.outbox_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'sending'
       AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM 'sending')
       AND app.kill_switch_engaged() THEN
        RAISE EXCEPTION 'kill switch engaged: sending is blocked' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER outbox_guard_trg BEFORE INSERT OR UPDATE ON app.outbox
    FOR EACH ROW EXECUTE FUNCTION app.outbox_guard();

CREATE TABLE app.outbox_items (
    outbox_id      uuid NOT NULL REFERENCES app.outbox (id),
    artifact_id    uuid NOT NULL REFERENCES app.artifacts (id),
    job_version_id uuid REFERENCES app.job_versions (id),
    filename       text NOT NULL CHECK (filename ~ '^[A-Za-z0-9._ -]{1,120}\.pdf$'),
    PRIMARY KEY (outbox_id, artifact_id)
);

CREATE TABLE app.delivery_log (
    id              bigserial PRIMARY KEY,
    outbox_id       uuid        NOT NULL REFERENCES app.outbox (id),
    attempt_no      integer     NOT NULL CHECK (attempt_no >= 1),
    outcome         text        NOT NULL CHECK (outcome IN (
        'accepted', 'rejected', 'transient_error', 'permanent_error', 'skipped_kill_switch')),
    provider_status text,
    detail_redacted text,
    at              timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX delivery_log_outbox_idx ON app.delivery_log (outbox_id, id);
CREATE TRIGGER delivery_log_append_only BEFORE UPDATE OR DELETE ON app.delivery_log
    FOR EACH ROW EXECUTE FUNCTION app.forbid_mutation();

CREATE TABLE app.dead_letters (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind        text        NOT NULL CHECK (kind IN (
        'scan', 'extraction', 'pdf', 'email', 'proposal', 'other')),
    ref_id      text,
    payload     jsonb       NOT NULL DEFAULT '{}'::jsonb,
    error       text        NOT NULL,
    attempts    integer     NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by text
);
CREATE INDEX dead_letters_open_idx ON app.dead_letters (kind, created_at) WHERE resolved_at IS NULL;

-- ---------- quotas, memory, operator feedback --------------------------------------------------

CREATE TABLE app.quota_usage (
    provider text           NOT NULL,
    day      date           NOT NULL,
    requests integer        NOT NULL DEFAULT 0 CHECK (requests >= 0),
    cost_usd numeric(12, 4) NOT NULL DEFAULT 0 CHECK (cost_usd >= 0),
    PRIMARY KEY (provider, day)
);

CREATE TABLE app.agent_memory (
    namespace  text        NOT NULL,
    key        text        NOT NULL,
    value      jsonb       NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (namespace, key)
);

CREATE TABLE app.operator_feedback (
    id           bigserial PRIMARY KEY,
    subject_type text        NOT NULL CHECK (subject_type IN ('company', 'source', 'job', 'general')),
    subject_id   text,
    feedback     text        NOT NULL CHECK (length(btrim(feedback)) > 0),
    created_by   text        NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

COMMENT ON SCHEMA app IS 'jobagent application schema. LangGraph checkpoint tables live in public (created by PostgresSaver.setup()).';
