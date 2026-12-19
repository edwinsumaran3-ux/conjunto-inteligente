ALTER TABLE professional_validation_records
  ADD COLUMN IF NOT EXISTS signed_payload_sha256 varchar(64),
  ADD COLUMN IF NOT EXISTS signature_b64 text,
  ADD COLUMN IF NOT EXISTS certificate_pem text,
  ADD COLUMN IF NOT EXISTS certificate_fingerprint varchar(128),
  ADD COLUMN IF NOT EXISTS timestamp_reference varchar(500),
  ADD COLUMN IF NOT EXISTS cryptographic_verification_status varchar(32)
    NOT NULL DEFAULT 'NOT_VERIFIED'
    CHECK (
      cryptographic_verification_status IN (
        'NOT_VERIFIED','VERIFIED','INVALID_SIGNATURE','INVALID_CERTIFICATE'
      )
    );

CREATE TABLE IF NOT EXISTS professional_identity_records (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  full_name varchar(200) NOT NULL,
  copnia_matricula varchar(100) NOT NULL,
  jurisdiction varchar(200) NOT NULL,
  discipline varchar(200) NOT NULL,
  education_or_experience_evidence text NOT NULL,
  copnia_verification_status varchar(32) NOT NULL DEFAULT 'NOT_VERIFIED'
    CHECK (copnia_verification_status IN ('NOT_VERIFIED','VERIFIED','EXPIRED','REJECTED')),
  copnia_verification_date date,
  copnia_verification_reference varchar(500),
  evidence_sha256 varchar(64),
  expires_at date,
  created_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, copnia_matricula)
);

CREATE INDEX IF NOT EXISTS ix_professional_identity_copnia
  ON professional_identity_records(tenant_id, copnia_matricula, copnia_verification_status);

ALTER TABLE professional_identity_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE professional_identity_records FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS professional_identity_records_tenant_isolation
  ON professional_identity_records;
CREATE POLICY professional_identity_records_tenant_isolation
  ON professional_identity_records
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS timestamp_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  deliverable_id varchar(200) NOT NULL,
  deliverable_version varchar(200) NOT NULL,
  content_sha256 varchar(64) NOT NULL,
  tsa_url varchar(1000),
  tsa_policy_oid varchar(200),
  timestamp_token bytea,
  timestamp_token_sha256 varchar(64),
  tsa_certificate_pem text,
  timestamped_at timestamptz,
  verification_status varchar(32) NOT NULL DEFAULT 'NOT_VERIFIED'
    CHECK (verification_status IN ('NOT_VERIFIED','VERIFIED','INVALID_TOKEN','INVALID_CERTIFICATE')),
  created_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id)
);

ALTER TABLE timestamp_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE timestamp_tokens FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS timestamp_tokens_tenant_isolation ON timestamp_tokens;
CREATE POLICY timestamp_tokens_tenant_isolation
  ON timestamp_tokens
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
