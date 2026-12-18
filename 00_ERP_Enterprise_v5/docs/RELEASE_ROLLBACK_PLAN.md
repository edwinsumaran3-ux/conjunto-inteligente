# Release Rollback Plan

1. Detener traffic nuevo a la revision candidata.
2. Preservar base, hashes, logs y artefactos existentes.
3. Mantener el estado de profesional validation y no liberar construccion.
4. Restaurar la imagen/API anterior.
5. Si la migracion 0017 no fue aplicada, no revertir tablas existentes.
6. Si fue aplicada y existe respaldo validado, restaurar desde el respaldo.
7. Las migraciones SQL son forward-only; no ejecutar scripts destructivos manuales.
8. Verificar `/healthz`, `/readyz` y `/api/v1/structural/capabilities` despues del rollback.
