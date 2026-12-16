-- Aislamiento multi-tenant con Row Level Security + auditoría append-only
CREATE TABLE tenant (id uuid PRIMARY KEY, name text NOT NULL);
CREATE TABLE app_user (
  id uuid PRIMARY KEY, tenant_id uuid REFERENCES tenant(id) NOT NULL,
  email citext UNIQUE, password_hash text, mfa_secret text,
  roles text[] NOT NULL DEFAULT '{}', created_at timestamptz DEFAULT now());

ALTER TABLE app_user ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON app_user
  USING (tenant_id = current_setting('app.tenant', true)::uuid);

-- Auditoría append-only: solo inserción, sin UPDATE/DELETE (regla por trigger)
CREATE TABLE audit_log (
  id bigserial PRIMARY KEY, tenant_id uuid, actor uuid, action text,
  entity text, entity_id text, payload jsonb, at timestamptz DEFAULT now());
REVOKE UPDATE, DELETE ON audit_log FROM PUBLIC;

CREATE OR REPLACE FUNCTION audit_append() RETURNS trigger AS $$
BEGIN
  INSERT INTO audit_log(tenant_id, actor, action, entity, entity_id, payload)
  VALUES (current_setting('app.tenant', true)::uuid, current_user,
          TG_OP, TG_TABLE_NAME, COALESCE(NEW.id::text, OLD.id::text),
          to_jsonb(COALESCE(NEW, OLD)));
  RETURN COALESCE(NEW, OLD);
END $$ LANGUAGE plpgsql;
