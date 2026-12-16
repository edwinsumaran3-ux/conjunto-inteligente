# Structural Design v2 integration

The original archive remains unchanged in `incoming-bim-v2`. This ERP module
vendors its preliminary beam, axial-column, footing, MEP-conflict, DXF, and
calculation-memo engine; it does not replace the existing 3D frame solver.

## API

All routes use the ERP JWT and tenant-scoped PostgreSQL session:

- `POST /api/v1/structural-design-v2/designs` creates a persisted draft.
- `GET /api/v1/structural-design-v2/designs` lists the current tenant's drafts.
- `GET /api/v1/structural-design-v2/designs/{id}` reads a draft.
- `GET /api/v1/structural-design-v2/designs/{id}/dxf` downloads the DXF.
- `GET /api/v1/structural-design-v2/designs/{id}/memo` downloads the memo.
- `GET /api/v1/structural-design-v2/designs/{id}/verify` checks the stored
  artifacts and JSON against their recorded SHA-256 digest.

Apply Alembic revision `0016_structural_design_v2` before using these routes.
Records and artifacts are stored together in `structural_design_v2_records`
under forced row-level security by tenant.

The workflow deliberately does not expose a server-side `approve` action.
Its signature service is not an engineer's personal signature, and the engine
does not calculate seismic/wind demand, column interaction/slenderness, or
complete geotechnical checks. Every generated item remains `DRAFT` and
`construction_authorized: false`, even when implemented checks pass. To record
a review, submit the artifact digest and deliverable identity to the existing
`POST /api/v1/digital-twin/bim/design/professional-validation` workflow; that
record also does not authenticate a signature or authorize construction.

This is a preliminary design aid, not a code-compliant or construction-ready
structural design. Verify the governing jurisdiction and applicable code with
the responsible licensed structural engineer.
