-- 014: registros persistentes de validacion profesional por tenant.
CREATE TABLE IF NOT EXISTS professional_validation_records (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  project_id varchar(200) NOT NULL,
  deliverable_id varchar(200) NOT NULL,
  deliverable_version varchar(200) NOT NULL,
  content_sha256 varchar(64) NOT NULL,
  professional_name varchar(200) NOT NULL,
  professional_id varchar(200) NOT NULL,
  discipline varchar(200) NOT NULL,
  jurisdiction varchar(200) NOT NULL,
  scope text NOT NULL,
  criteria text NOT NULL,
  conditions text,
  status varchar(32) NOT NULL
    CHECK (status IN ('VALIDATED', 'VALIDATED_WITH_CONDITIONS', 'REJECTED')),
  review_date date NOT NULL,
  valid_until date,
  signature_reference varchar(500) NOT NULL,
  recorded_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (valid_until IS NULL OR valid_until >= review_date),
  UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS ix_professional_validation_deliverable
  ON professional_validation_records(
    tenant_id, deliverable_id, deliverable_version, created_at DESC
  );

ALTER TABLE professional_validation_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE professional_validation_records FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS professional_validation_records_tenant_isolation
  ON professional_validation_records;
CREATE POLICY professional_validation_records_tenant_isolation
  ON professional_validation_records
  USING (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  )
  WITH CHECK (
    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
  );

