ALTER TABLE twin_bim_conversions
  DROP CONSTRAINT IF EXISTS twin_bim_conversions_tenant_id_source_sha256_key;

ALTER TABLE twin_bim_conversions
  ADD COLUMN IF NOT EXISTS viewer_html bytea;

CREATE UNIQUE INDEX IF NOT EXISTS uq_twin_bim_conversions_tenant_source_engine
  ON twin_bim_conversions(tenant_id, source_sha256, converter_engine);
