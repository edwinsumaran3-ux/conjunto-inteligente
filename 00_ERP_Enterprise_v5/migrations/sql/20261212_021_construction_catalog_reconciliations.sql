CREATE TABLE IF NOT EXISTS construction_catalog_reconciliations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  import_batch_id uuid NOT NULL,
  file_sha256 varchar(64) NOT NULL,
  rows_reconciled integer NOT NULL CHECK (rows_reconciled > 0),
  previous_source_types jsonb NOT NULL DEFAULT '[]'::jsonb,
  previous_source_names jsonb NOT NULL DEFAULT '[]'::jsonb,
  reconciled_by uuid,
  reconciled_at timestamptz NOT NULL DEFAULT now(),
  note varchar(500) NOT NULL,
  CONSTRAINT uq_construction_catalog_reconciliation
    UNIQUE (tenant_id, import_batch_id),
  CONSTRAINT fk_construction_catalog_reconciliation_batch
    FOREIGN KEY (tenant_id, import_batch_id)
    REFERENCES construction_price_import_batches (tenant_id, id) ON DELETE CASCADE
);
ALTER TABLE construction_catalog_reconciliations ENABLE ROW LEVEL SECURITY;
ALTER TABLE construction_catalog_reconciliations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS construction_catalog_reconciliations_tenant_isolation
  ON construction_catalog_reconciliations;
CREATE POLICY construction_catalog_reconciliations_tenant_isolation
  ON construction_catalog_reconciliations
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());
