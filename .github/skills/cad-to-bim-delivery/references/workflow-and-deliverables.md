# Workflow and deliverable contract

## Status vocabulary

- `analysis-only`: source review or checklist; no BIM model created.
- `draft`: proposed, incomplete geometry or schedules requiring discipline review.
- `blocked`: a required source, tool, jurisdiction, or decision is missing.
- `review-ready`: a real artifact exists and required checks were run; this does not mean approved for construction.
- `approved`: only when an identified, authorized human reviewer records approval and scope. Never infer approval from a generated artifact.

## Minimum report

1. Project/tenant scope and date; source filenames, revisions, hashes if actually computed, and source rights/authorization.
2. Available tools and actions actually run, including tool/version and logs or outputs. Explicitly list actions not run.
3. Unit/coordinate basis, calibration evidence, precision and uncertainty.
4. Discipline coverage matrix, each with sources, proposed objects/connections, confidence, unknowns, and reviewer.
5. Issue register for clashes, missing evidence, unsupported entities, and decisions.
6. Native BIM/IFC output status, path, schema, checks run, failed/not-run checks, and review status. Never list a target path as an output unless the file exists.
7. Digital-twin mapping and sensor readiness status, kept separate from model creation and physical installation.
8. Memory proposal/persistence status and explicit training status.

## Element record

For each proposed object, record:

`source_file`, `revision`, `sheet/layout`, `layer/block/entity` when available, `source_identifier`, `building`, `storey/zone`, `discipline`, `proposed_object`, `proposed_IFC_class` when justified, `source_measurements`, `source_units`, `normalized_measurements`, `conversion_evidence`, `uncertainty`, `confidence`, `assumptions`, `open_issue_ids`, `reviewer_role`, and `status`.

Represent unknown values as unknown/null with an issue; do not fill required-looking fields with guessed defaults. Preserve the source measurement alongside any normalized value.

## Issue severity

- `blocker`: unsafe or materially misleading to proceed (unknown units, missing design source, unresolved life-safety/structural conflict, absent tool).
- `major`: prevents meaningful discipline coordination or IFC acceptance.
- `minor`: traceable quality issue that does not conceal missing design evidence.

Never downgrade a blocker merely to make a model appear complete.
