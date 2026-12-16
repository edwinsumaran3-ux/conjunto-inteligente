CREATE TABLE IF NOT EXISTS structural_design_v2_records (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  project_id uuid NOT NULL,
  revision varchar(8) NOT NULL,
  status varchar(16) NOT NULL DEFAULT 'DRAFT'
    CHECK (status = 'DRAFT'),
  request_json jsonb NOT NULL,
  report_json jsonb NOT NULL,
  dxf_data bytea NOT NULL,
  memo_data bytea NOT NULL,
  artifact_sha256 varchar(64) NOT NULL
    CHECK (artifact_sha256 ~ '^[0-9a-f]{64}$'),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS ix_structural_design_v2_project
  ON structural_design_v2_records (tenant_id, project_id, created_at DESC);

ALTER TABLE structural_design_v2_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE structural_design_v2_records FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS structural_design_v2_tenant_isolation
  ON structural_design_v2_records;
CREATE POLICY structural_design_v2_tenant_isolation
  ON structural_design_v2_records
  USING (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  );
