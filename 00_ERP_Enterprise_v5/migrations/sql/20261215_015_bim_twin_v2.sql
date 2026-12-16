CREATE TABLE IF NOT EXISTS twin_bim_elements (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  model_key varchar(180) NOT NULL,
  model_version varchar(80) NOT NULL,
  global_id varchar(22) NOT NULL,
  entity_type varchar(120) NOT NULL,
  name varchar(500),
  level_name varchar(240),
  psets jsonb NOT NULL DEFAULT '{}'::jsonb,
  mesh jsonb NOT NULL,
  content_sha256 varchar(64),
  professional_validation_status varchar(32) NOT NULL DEFAULT 'PENDING_PROFESSIONAL_VALIDATION',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, model_key, model_version, global_id)
);
CREATE INDEX IF NOT EXISTS ix_twin_bim_elements_model ON twin_bim_elements(tenant_id, model_key, model_version);
ALTER TABLE twin_bim_elements ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_elements FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_elements_tenant_isolation ON twin_bim_elements;
CREATE POLICY twin_bim_elements_tenant_isolation ON twin_bim_elements
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS twin_bim_sensors (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  sensor_key varchar(64) NOT NULL,
  global_id varchar(22) NOT NULL,
  metric varchar(120) NOT NULL,
  unit varchar(32) NOT NULL DEFAULT '',
  low_value double precision NOT NULL,
  high_value double precision NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (low_value < high_value),
  UNIQUE (tenant_id, sensor_key)
);
CREATE INDEX IF NOT EXISTS ix_twin_bim_sensors_guid ON twin_bim_sensors(tenant_id, global_id);
ALTER TABLE twin_bim_sensors ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_sensors FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_sensors_tenant_isolation ON twin_bim_sensors;
CREATE POLICY twin_bim_sensors_tenant_isolation ON twin_bim_sensors
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS twin_bim_readings (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL,
  sensor_key varchar(64) NOT NULL,
  observed_at timestamptz NOT NULL DEFAULT now(),
  value double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_twin_bim_readings_sensor ON twin_bim_readings(tenant_id, sensor_key, observed_at DESC);
ALTER TABLE twin_bim_readings ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_readings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_readings_tenant_isolation ON twin_bim_readings;
CREATE POLICY twin_bim_readings_tenant_isolation ON twin_bim_readings
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS twin_bim_alarms (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  sensor_key varchar(64) NOT NULL,
  opened_at timestamptz NOT NULL DEFAULT now(),
  closed_at timestamptz,
  value double precision NOT NULL,
  acknowledged_by uuid,
  acknowledged_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_twin_bim_alarms_active ON twin_bim_alarms(tenant_id, sensor_key, closed_at);
ALTER TABLE twin_bim_alarms ENABLE ROW LEVEL SECURITY;
ALTER TABLE twin_bim_alarms FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS twin_bim_alarms_tenant_isolation ON twin_bim_alarms;
CREATE POLICY twin_bim_alarms_tenant_isolation ON twin_bim_alarms
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
