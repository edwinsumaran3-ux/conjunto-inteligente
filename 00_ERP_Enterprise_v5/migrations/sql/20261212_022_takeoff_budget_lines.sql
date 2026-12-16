CREATE TABLE IF NOT EXISTS takeoff_budget_lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    line_number integer NOT NULL CHECK (line_number > 0),
    chapter varchar(180) NOT NULL,
    item varchar(240) NOT NULL,
    code varchar(100) NOT NULL,
    product varchar(300) NOT NULL,
    brand varchar(200),
    category varchar(120) NOT NULL DEFAULT '',
    line_type varchar(40) NOT NULL,
    quantity_status varchar(32) NOT NULL,
    price_source varchar(24) NOT NULL,
    country_code char(2) NOT NULL CHECK (country_code IN ('CO', 'PE')),
    currency char(3) NOT NULL CHECK (currency IN ('COP', 'PEN')),
    unit varchar(40) NOT NULL,
    work_quantity numeric(24, 6) NOT NULL CHECK (work_quantity >= 0),
    waste_fraction numeric(12, 8) NOT NULL CHECK (waste_fraction >= 0),
    rounding varchar(32) NOT NULL,
    purchase_quantity numeric(24, 6) NOT NULL CHECK (purchase_quantity >= 0),
    unit_price_min numeric(24, 6),
    unit_price_average numeric(24, 6),
    unit_price_max numeric(24, 6),
    subtotal_min numeric(28, 6),
    subtotal_average numeric(28, 6),
    subtotal_max numeric(28, 6),
    rule_expression text NOT NULL,
    source_global_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    price_observation_id uuid,
    price_source_name varchar(240),
    price_source_reference varchar(240),
    price_observed_on date,
    tax_treatment varchar(16) NOT NULL DEFAULT 'UNKNOWN'
        CHECK (tax_treatment IN ('INCLUDED', 'EXCLUDED', 'UNKNOWN')),
    price_notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_takeoff_budget_price_source
        CHECK (price_source IN ('CATALOG', 'ESTIMATED', 'NO_PRICE')),
    CONSTRAINT ck_takeoff_budget_quantity_status
        CHECK (quantity_status IN ('IFC_QTO', 'DERIVED_GEOMETRY', 'DERIVED_WITH_ASSUMPTIONS', 'PARAMETRIC')),
    CONSTRAINT ck_takeoff_budget_prices_complete
        CHECK (
            (price_source = 'NO_PRICE'
                AND unit_price_min IS NULL AND unit_price_average IS NULL AND unit_price_max IS NULL
                AND subtotal_min IS NULL AND subtotal_average IS NULL AND subtotal_max IS NULL)
            OR
            (price_source IN ('CATALOG', 'ESTIMATED')
                AND unit_price_min IS NOT NULL AND unit_price_average IS NOT NULL AND unit_price_max IS NOT NULL
                AND subtotal_min IS NOT NULL AND subtotal_average IS NOT NULL AND subtotal_max IS NOT NULL)
        ),
    CONSTRAINT uq_takeoff_budget_lines_identity UNIQUE (tenant_id, run_id, line_number),
    CONSTRAINT fk_takeoff_budget_lines_run
        FOREIGN KEY (tenant_id, run_id)
        REFERENCES takeoff_runs (tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_takeoff_budget_lines_price_observation
        FOREIGN KEY (price_observation_id)
        REFERENCES construction_material_price_observations (id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_takeoff_budget_lines_run_chapter
    ON takeoff_budget_lines (tenant_id, run_id, chapter, line_number);
CREATE INDEX IF NOT EXISTS ix_takeoff_budget_lines_source
    ON takeoff_budget_lines (tenant_id, run_id, price_source);
ALTER TABLE takeoff_budget_lines ENABLE ROW LEVEL SECURITY;
ALTER TABLE takeoff_budget_lines FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS takeoff_budget_lines_tenant_isolation ON takeoff_budget_lines;
CREATE POLICY takeoff_budget_lines_tenant_isolation ON takeoff_budget_lines
    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
