CREATE UNIQUE INDEX IF NOT EXISTS ux_twin_model_versions_tenant_id
    ON twin_model_versions (tenant_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_twin_cde_documents_tenant_id
    ON twin_cde_documents (tenant_id, id);

CREATE TABLE IF NOT EXISTS takeoff_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    model_version_id uuid NOT NULL,
    cde_document_id uuid NOT NULL,
    cde_revision_id varchar(80) NOT NULL,
    input_sha256 varchar(64) NOT NULL,
    ruleset_version varchar(80) NOT NULL,
    engine_version varchar(40) NOT NULL,
    idempotency_key varchar(160) NOT NULL,
    status varchar(32) NOT NULL DEFAULT 'queued',
    contract_status varchar(40) NOT NULL DEFAULT 'VALIDACION_PENDIENTE',
    costing_status varchar(32) NOT NULL DEFAULT 'NOT_CALCULATED',
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    worker_id varchar(160),
    locked_at timestamptz,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    issues jsonb NOT NULL DEFAULT '[]'::jsonb,
    output_sha256 varchar(64),
    error_code varchar(80),
    error_detail varchar(500),
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz,
    CONSTRAINT ck_takeoff_runs_status CHECK (
        status IN ('queued', 'processing', 'completed', 'completed_with_warnings', 'failed')
    ),
    CONSTRAINT uq_takeoff_runs_tenant_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_takeoff_runs_idempotency UNIQUE (tenant_id, idempotency_key),
    CONSTRAINT fk_takeoff_runs_model FOREIGN KEY (tenant_id, model_version_id)
        REFERENCES twin_model_versions (tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_takeoff_runs_document FOREIGN KEY (tenant_id, cde_document_id)
        REFERENCES twin_cde_documents (tenant_id, id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_takeoff_runs_queue
    ON takeoff_runs (tenant_id, status, locked_at, created_at);
CREATE INDEX IF NOT EXISTS ix_takeoff_runs_model
    ON takeoff_runs (tenant_id, model_version_id, created_at DESC);
ALTER TABLE takeoff_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE takeoff_runs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS takeoff_runs_tenant_isolation ON takeoff_runs;
CREATE POLICY takeoff_runs_tenant_isolation ON takeoff_runs
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS takeoff_quantities (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    global_id varchar(64) NOT NULL,
    express_id integer NOT NULL CHECK (express_id > 0),
    entity_class varchar(120) NOT NULL,
    quantity_code varchar(120) NOT NULL,
    magnitude varchar(24) NOT NULL,
    value numeric(24, 6) NOT NULL,
    unit varchar(24) NOT NULL,
    method varchar(40) NOT NULL,
    status varchar(24) NOT NULL,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_takeoff_quantities_identity
        UNIQUE (tenant_id, run_id, express_id, quantity_code),
    CONSTRAINT fk_takeoff_quantities_run FOREIGN KEY (tenant_id, run_id)
        REFERENCES takeoff_runs (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_takeoff_quantities_global_id
    ON takeoff_quantities (tenant_id, run_id, global_id);
CREATE INDEX IF NOT EXISTS ix_takeoff_quantities_code
    ON takeoff_quantities (tenant_id, run_id, quantity_code, express_id);
ALTER TABLE takeoff_quantities ENABLE ROW LEVEL SECURITY;
ALTER TABLE takeoff_quantities FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS takeoff_quantities_tenant_isolation ON takeoff_quantities;
CREATE POLICY takeoff_quantities_tenant_isolation ON takeoff_quantities
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS takeoff_comparisons (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    global_id varchar(64) NOT NULL,
    express_id integer NOT NULL CHECK (express_id > 0),
    quantity_code varchar(120) NOT NULL,
    magnitude varchar(24) NOT NULL,
    unit varchar(24) NOT NULL,
    qto_value numeric(24, 6),
    geometry_value numeric(24, 6),
    relative_delta numeric(18, 8),
    threshold numeric(18, 8) NOT NULL,
    status varchar(24) NOT NULL,
    reason varchar(240),
    CONSTRAINT uq_takeoff_comparisons_identity
        UNIQUE (tenant_id, run_id, express_id, quantity_code),
    CONSTRAINT ck_takeoff_comparisons_status
        CHECK (status IN ('pass', 'conflict', 'not_comparable')),
    CONSTRAINT fk_takeoff_comparisons_run FOREIGN KEY (tenant_id, run_id)
        REFERENCES takeoff_runs (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_takeoff_comparisons_status
    ON takeoff_comparisons (tenant_id, run_id, status, express_id);
ALTER TABLE takeoff_comparisons ENABLE ROW LEVEL SECURITY;
ALTER TABLE takeoff_comparisons FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS takeoff_comparisons_tenant_isolation ON takeoff_comparisons;
CREATE POLICY takeoff_comparisons_tenant_isolation ON takeoff_comparisons
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS takeoff_run_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    event_type varchar(80) NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_takeoff_run_events_run FOREIGN KEY (tenant_id, run_id)
        REFERENCES takeoff_runs (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_takeoff_run_events_run
    ON takeoff_run_events (tenant_id, run_id, recorded_at, id);
ALTER TABLE takeoff_run_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE takeoff_run_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS takeoff_run_events_tenant_isolation ON takeoff_run_events;
CREATE POLICY takeoff_run_events_tenant_isolation ON takeoff_run_events
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
