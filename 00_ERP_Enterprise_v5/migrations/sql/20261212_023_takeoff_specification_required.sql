ALTER TABLE takeoff_budget_lines
    DROP CONSTRAINT IF EXISTS ck_takeoff_budget_quantity_status;

ALTER TABLE takeoff_budget_lines
    ADD CONSTRAINT ck_takeoff_budget_quantity_status
    CHECK (
        quantity_status IN (
            'IFC_QTO',
            'DERIVED_GEOMETRY',
            'DERIVED_WITH_ASSUMPTIONS',
            'PARAMETRIC',
            'SPECIFICATION_REQUIRED'
        )
    );
