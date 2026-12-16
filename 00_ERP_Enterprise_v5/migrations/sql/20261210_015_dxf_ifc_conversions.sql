CREATE TABLE IF NOT EXISTS twin_bim_conversions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  model_version_id uuid REFERENCES twin_model_versions(id) ON DELETE SET NULL,
  source_filename varchar(300) NOT NULL,
  source_media_type varchar(120) NOT NULL DEFAULT 'application/dxf',
  source_sha256 varchar(64) NOT NULL,
  source_size_bytes bigint NOT NULL,
  output_filename varchar(300) NOT NULL,
  output_sha256 varchar(64) NOT NULL,
  output_size_bytes bigint NOT NULL,
  converter_engine varchar(120) NOT NULL,
  status varchar(24) NOT NULL DEFAULT 'DRAFT',
  quality_status varchar(24) NOT NULL DEFAULT 'REVIEW_REQUIRED',
  confidence double precision NOT NULL DEFAULT 0.55 CHECK (confidence BETWEEN 0 AND 1),
  source_entity_count integer NOT NULL DEFAULT 0,
  converted_entity_count integer NOT NULL DEFAULT 0,
  report jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, source_sha256)
);

CREATE INDEX IF NOT EXISTS ix_twin_bim_conversions_model ON twin_bim_conversions(tenant_id, model_version_id);
ALTER TABLE twin_bim_conversions ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_conversions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_conversions_tenant_isolation ON twin_bim_conversions;
CREATE POLICY twin_bim_conversions_tenant_isolation ON twin_bim_conversions
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
