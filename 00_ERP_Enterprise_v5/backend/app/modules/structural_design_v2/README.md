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

See [`docs/MATRIZ_BRECHAS_ESTRUCTURALES_COLOMBIA.md`](../../../../docs/MATRIZ_BRECHAS_ESTRUCTURALES_COLOMBIA.md)
for the current Colombia requirements-to-code gap map and implementation order.

## Biaxial column interaction (isolated preliminary utility)

`engine/column_interaction.py` adds a rectangular tied-column P-Mx-My check
using the vendored upstream engine under `engine/vendor/`. It is deliberately
not called by `build_report`, the API, or the design approval workflow. Its
factors are from the upstream ACI 318-25 implementation and have not been
validated as an implementation of the Colombian NSR-10. Its return value is
always `DRAFT` and requires professional validation; `ok` only means that this
limited calculation is within its own modeled interaction surface and steel
ratio bounds. It does not establish NSR-10 compliance or construction
authorization.

Before connecting it to a report or API, validate the equations and factors
against the applicable NSR-10 provisions and amendments, add applicable
slenderness/moment magnification, seismic detailing and load combinations, and
have the implementation checked by a qualified Colombian structural engineer.
The source and upstream MIT license/provenance are retained in
`engine/vendor/`.

The report profile is fixed to `ACI318-19 + ASCE7-22 (preliminar)` so a caller
cannot label these calculations as NSR-10. Wind and earthquake effects are not
provided to this engine; combination rows containing W/E therefore carry zero
for those effects. The report states this explicitly and marks Colombian
normative compliance as `NOT_ESTABLISHED`.
