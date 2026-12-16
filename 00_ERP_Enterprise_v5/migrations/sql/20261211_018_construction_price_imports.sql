CREATE TABLE IF NOT EXISTS construction_price_import_batches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  import_kind varchar(24) NOT NULL CHECK (import_kind IN ('PRICE', 'COST_INDEX')),
  file_sha256 varchar(64) NOT NULL,
  filename varchar(255) NOT NULL,
  source_name varchar(240),
  row_count integer NOT NULL CHECK (row_count > 0),
  imported_by uuid,
  imported_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, import_kind, file_sha256),
  UNIQUE (tenant_id, id)
);
ALTER TABLE construction_price_import_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE construction_price_import_batches FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS construction_price_import_batches_tenant_isolation
  ON construction_price_import_batches;
CREATE POLICY construction_price_import_batches_tenant_isolation
  ON construction_price_import_batches
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());

ALTER TABLE construction_material_price_observations
  ADD COLUMN IF NOT EXISTS import_batch_id uuid,
  ADD COLUMN IF NOT EXISTS import_row_number integer;
ALTER TABLE construction_material_price_observations
  DROP CONSTRAINT IF EXISTS construction_material_price_observations_import_batch_fk;
ALTER TABLE construction_material_price_observations
  ADD CONSTRAINT construction_material_price_observations_import_batch_fk
  FOREIGN KEY (tenant_id, import_batch_id)
  REFERENCES construction_price_import_batches (tenant_id, id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS ux_construction_price_import_row
  ON construction_material_price_observations (tenant_id, import_batch_id, import_row_number)
  WHERE import_batch_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS construction_cost_index_observations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  country_code char(2) NOT NULL CHECK (country_code IN ('CO', 'PE')),
  source_name varchar(240) NOT NULL,
  source_url text,
  series_code varchar(120) NOT NULL,
  series_name varchar(300) NOT NULL,
  region_code varchar(32),
  reference_period date NOT NULL CHECK (EXTRACT(DAY FROM reference_period) = 1),
  index_value numeric(20, 8) NOT NULL CHECK (index_value > 0),
  base_period varchar(80),
  published_on date,
  import_batch_id uuid,
  import_row_number integer,
  imported_by uuid,
  imported_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, import_batch_id)
    REFERENCES construction_price_import_batches (tenant_id, id) ON DELETE CASCADE,
  CHECK (source_url IS NULL OR source_url ~ '^https?://')
);
CREATE INDEX IF NOT EXISTS ix_construction_cost_index_series
  ON construction_cost_index_observations
    (tenant_id, country_code, series_code, region_code, reference_period DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ux_construction_cost_index_import_row
  ON construction_cost_index_observations (tenant_id, import_batch_id, import_row_number)
  WHERE import_batch_id IS NOT NULL;
ALTER TABLE construction_cost_index_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE construction_cost_index_observations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS construction_cost_index_observations_tenant_isolation
  ON construction_cost_index_observations;
CREATE POLICY construction_cost_index_observations_tenant_isolation
  ON construction_cost_index_observations
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());
