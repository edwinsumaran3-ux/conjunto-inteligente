CREATE TABLE IF NOT EXISTS construction_materials (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  country_code char(2) NOT NULL CHECK (country_code IN ('CO', 'PE')),
  code varchar(100) NOT NULL,
  name varchar(300) NOT NULL,
  category varchar(120) NOT NULL,
  unit varchar(40) NOT NULL,
  active boolean NOT NULL DEFAULT true,
  created_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, country_code, code),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, country_code, id)
);
CREATE INDEX IF NOT EXISTS ix_construction_materials_search
  ON construction_materials (tenant_id, country_code, category, name);
ALTER TABLE construction_materials ENABLE ROW LEVEL SECURITY;
ALTER TABLE construction_materials FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS construction_materials_tenant_isolation ON construction_materials;
CREATE POLICY construction_materials_tenant_isolation ON construction_materials
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());

CREATE TABLE IF NOT EXISTS construction_material_price_observations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  material_id uuid NOT NULL,
  country_code char(2) NOT NULL CHECK (country_code IN ('CO', 'PE')),
  region_code varchar(32),
  currency char(3) NOT NULL CHECK (currency IN ('COP', 'PEN')),
  unit_price numeric(20, 6) NOT NULL CHECK (unit_price > 0),
  source_type varchar(24) NOT NULL CHECK (source_type IN ('PUBLIC_INDEX', 'SUPPLIER_QUOTE', 'MANUAL')),
  source_name varchar(240) NOT NULL,
  source_url text,
  source_reference varchar(240),
  observed_on date NOT NULL,
  valid_until date,
  tax_treatment varchar(16) NOT NULL CHECK (tax_treatment IN ('INCLUDED', 'EXCLUDED', 'UNKNOWN')),
  tax_code varchar(80),
  notes text,
  imported_by uuid,
  imported_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, country_code, material_id)
    REFERENCES construction_materials (tenant_id, country_code, id) ON DELETE CASCADE,
  CHECK (valid_until IS NULL OR valid_until >= observed_on),
  CHECK ((country_code = 'CO' AND currency = 'COP') OR (country_code = 'PE' AND currency = 'PEN'))
);
CREATE INDEX IF NOT EXISTS ix_construction_price_observations_lookup
  ON construction_material_price_observations
    (tenant_id, material_id, country_code, region_code, observed_on DESC, imported_at DESC);
ALTER TABLE construction_material_price_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE construction_material_price_observations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS construction_material_price_observations_tenant_isolation
  ON construction_material_price_observations;
CREATE POLICY construction_material_price_observations_tenant_isolation
  ON construction_material_price_observations
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());

CREATE UNIQUE INDEX IF NOT EXISTS ux_twin_model_versions_tenant_id
  ON twin_model_versions (tenant_id, id);

CREATE TABLE IF NOT EXISTS twin_bim_material_selections (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  model_version_id uuid NOT NULL,
  element_global_id varchar(64) NOT NULL,
  material_id uuid,
  not_applicable boolean NOT NULL DEFAULT false,
  selection_note text,
  selected_by uuid,
  selected_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, model_version_id)
    REFERENCES twin_model_versions (tenant_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, material_id)
    REFERENCES construction_materials (tenant_id, id),
  CHECK ((material_id IS NULL AND not_applicable) OR (material_id IS NOT NULL AND NOT not_applicable)),
  UNIQUE (tenant_id, model_version_id, element_global_id)
);
CREATE INDEX IF NOT EXISTS ix_twin_bim_material_selections_model
  ON twin_bim_material_selections (tenant_id, model_version_id);
ALTER TABLE twin_bim_material_selections ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_material_selections FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_material_selections_tenant_isolation
  ON twin_bim_material_selections;
CREATE POLICY twin_bim_material_selections_tenant_isolation
  ON twin_bim_material_selections
  USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant());
