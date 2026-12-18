CREATE TABLE IF NOT EXISTS structural_project_proposals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  project_id uuid NOT NULL,
  title varchar(240) NOT NULL,
  status varchar(32) NOT NULL DEFAULT 'DRAFT_REQUIREMENTS'
    CHECK (status IN (
      'DRAFT_REQUIREMENTS','SUBMITTED_REQUIREMENTS','PROPOSAL_READY',
      'CLIENT_ACCEPTED','PROFESSIONAL_SUBMITTED','FINAL_DXF','FINAL_IFC',
      'PROFESSIONAL_VALIDATED','REJECTED','ARCHIVED'
    )),
  requirements_json jsonb NOT NULL DEFAULT '{}'::jsonb,
  proposal_json jsonb,
  preliminary_dxf_data bytea,
  preliminary_ifc_data bytea,
  final_dxf_data bytea,
  final_ifc_data bytea,
  final_memo_data bytea,
  source_files jsonb NOT NULL DEFAULT '[]'::jsonb,
  professional_identity_id uuid,
  professional_signature_id uuid,
  content_sha256 varchar(64),
  accepted_by uuid,
  accepted_at timestamptz,
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS ix_structural_project_proposals_project
  ON structural_project_proposals(tenant_id, project_id, updated_at DESC);

ALTER TABLE structural_project_proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE structural_project_proposals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS structural_project_proposals_tenant_isolation
  ON structural_project_proposals;
CREATE POLICY structural_project_proposals_tenant_isolation
  ON structural_project_proposals
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

CREATE TABLE IF NOT EXISTS structural_proposal_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  proposal_id uuid NOT NULL,
  event_type varchar(64) NOT NULL,
  from_status varchar(32),
  to_status varchar(32),
  actor_id uuid,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS ix_structural_proposal_events_proposal
  ON structural_proposal_events(tenant_id, proposal_id, created_at DESC);

ALTER TABLE structural_proposal_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE structural_proposal_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS structural_proposal_events_tenant_isolation
  ON structural_proposal_events;
CREATE POLICY structural_proposal_events_tenant_isolation
  ON structural_proposal_events
  USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);

ALTER TABLE twin_bim_conversions
  ADD COLUMN IF NOT EXISTS active_publication boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS superseded_by uuid,
  ADD COLUMN IF NOT EXISTS publication_lock_version bigint NOT NULL DEFAULT 1;

CREATE UNIQUE INDEX IF NOT EXISTS uq_twin_bim_conversions_tenant_active_model
  ON twin_bim_conversions(tenant_id, model_version_id)
  WHERE active_publication;
