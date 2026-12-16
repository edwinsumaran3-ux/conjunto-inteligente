# Reporting module

Status: IMPLEMENTED for read-only construction portfolio and BIM report snapshots.

The reporting agent reads tenant-scoped source records and produces JSON, standalone
HTML, and XLSX snapshots on demand. It does not write into source domains, alter
financial records, or generate estimates for missing values.

## Invariants

- Every query is restricted by the authenticated tenant and uses the tenant session.
- A model-specific request must resolve to a model visible to that tenant.
- Financial documents and inventory are tenant-level unless a verified project
  relationship exists; they must not be allocated to a BIM model or construction stage.
- Imported material prices remain dated reference observations, not proof of purchase.
- Missing schedule, stage, budget, quantity, or cost relationships are surfaced as
  coverage gaps and left blank in exports.
- Generated exports are uncached snapshots; the source data is queried again for each
  request.
