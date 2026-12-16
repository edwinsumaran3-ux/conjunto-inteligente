# Project memory and model-training governance

## Current system distinction

- The `agent-memory` API persists tenant-scoped memory records; this is retrieval/persistence, not neural-network training.
- The `neural` API registers model artifacts and audits inference. It is not a training, fine-tuning, dataset-curation, or evaluation pipeline.
- No drawing-to-memory or model-training workflow is connected to the CAD/BIM agents. Never claim training, learning, or persistence unless the relevant operation ran and returned verifiable evidence.

## Memory proposal rules

1. Propose only durable, useful project conventions or approved decisions; include exact content, source, tenant/project scope, version/date, confidence, owner, and review/expiry date.
2. Exclude raw drawings/models, personal data, credentials, access-control/security details, unapproved design guesses, temporary statuses, and sensitive commercial information.
3. Never move facts or embeddings across tenants. Tenant isolation is mandatory.
4. Show the exact proposed memory and destination to the authorized user and wait for explicit approval before a write. If the write tool/API is unavailable or scope cannot be verified, leave it `not persisted`.
5. Provide correction/deletion process and provenance for each persisted item.

## Model-training requirements (not implemented)

Training or fine-tuning requires a separate, explicitly authorized program: documented rights and consent for each dataset, privacy/security review, tenant segregation, lawful retention/deletion, curated labels, data provenance, leakage-resistant train/validation/test splits, baseline and acceptance metrics, bias/error analysis, model registry/version/hash, reproducible evaluation, human approval, rollback, and inference audit.

Do not use a customer's DWG/DXF/IFC to train or improve a shared model by default. Do not describe a memory store, embedding, or inference audit as training. Until the training pipeline and governance exist, report model training as `not available`.
