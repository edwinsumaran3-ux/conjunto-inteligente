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
