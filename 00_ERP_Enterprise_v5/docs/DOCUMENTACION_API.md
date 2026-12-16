# Documentación API BIM estructural: estado actual y propuesta

Las rutas actuales requieren autenticación y alcance por tenant, salvo validadores de archivo que explícitamente no escriben datos. Los contratos exactos deben confirmarse contra OpenAPI antes de clientes externos. Esta auditoría no agregó endpoints.

## Rutas existentes relevantes

| Método y ruta | Estado/uso |
|---|---|
| `POST /api/v1/digital-twin/bim/ifc/validate` | Valida sintaxis/estructura IFC e informa límites de verificaciones; no certifica el modelo |
| `POST /api/v1/digital-twin/bim/ifc/import` | Importa IFC y materializa entidades/nodos/bindings de gemelo según opciones |
| `POST /api/v1/digital-twin/bim/ifc/spatial/import` | Importa contexto espacial IFC |
| `GET /api/v1/digital-twin/model-versions` | Lista versiones almacenadas |
| `GET /api/v1/digital-twin/model-versions/{model_version_id}/file` | Entrega el IFC almacenado con tenant scope |
| `GET /api/v1/digital-twin/model-versions/{model_version_id}/structural-readiness` | Reporte `structural-readiness-v2`: inventario, unidades, GlobalId, placement, entidades estructurales IFC y entradas faltantes; `BLOCKED_INPUTS_NOT_PROVIDED` se limita al alcance `STRUCTURAL_ANALYSIS_ONLY`. No bloquea takeoff/presupuesto ni ejecuta análisis |
| `POST /api/v1/digital-twin/bim/dxf/preflight` | Reporta unidades/evidencia de plano CAD antes de conversión |
| `POST /api/v1/digital-twin/bim/dxf/to-ifc` | Convierte DXF a borrador IFC; no realiza diseño estructural |
| `POST /api/v1/digital-twin/takeoffs/runs` y `GET /runs/{run_id}` | Ejecuta/consulta takeoff, cantidades, comparaciones, presupuesto e informes bajo el prefijo `/api/v1/digital-twin/takeoffs`; el perfil CS-05 genera una propuesta determinista y no depende del contrato de análisis estructural |
| `POST /api/v1/digital-twin/bindings` | Enlaza un GUID externo/IFC con un nodo operativo |
| `GET/POST /api/v1/digital-twin/simulations/...` | Crea y prueba sensores virtuales; valores sintéticos identificados como simulados |
| `POST /api/v1/edge-transport/telemetry/batch` | Ingesta de gateway físico autenticado; no prueba calibración ni instalación en obra |

La API actual de readiness está implementada en `backend/app/modules/digital_twin/api/bim_router.py`; los contratos de frontend están en `frontend/bim/src/api.ts`. El conversor DXF está en `backend/app/modules/digital_twin/api/dxf_to_ifc.py`.

## Contratos que faltan (no implementados)

No exponerlos hasta aprobación y definición de schema:

- `POST .../structural-models` para registrar versión estructural derivada y procedencia.
- `POST .../structural-models/{id}/validate` para errores/brechas geométricas y datos requeridos.
- `POST .../structural-models/{id}/analysis-runs` para análisis versionado, con jurisdicción/edición y entradas completas.
- `GET .../analysis-runs/{id}` para estado, entradas/hash, hipótesis, resultados, warnings y validación.
- `POST .../analysis-runs/{id}/design` y `.../reinforcement` para resultados revisables; nunca inferir acero sin parámetros.
- `POST .../drawings/dxf` para empaquetar DXF desde resultados aprobados, devolver estado de revisión y hash.
- `POST .../ifc/export` para generar nueva versión derivada con control de pérdidas; no sobrescribir IFC fuente.
- `POST .../sensor-assignments` para propuesta/instalación vinculada a GlobalId, coordenadas y estado físico.

## Reglas del contrato futuro

Entradas con unidades explícitas; modelo fuente/version/hash; país y edición normativa obligatorios para cálculo; solicitud idempotente; resultados recuperables asíncronamente si son pesados; tenant-scoped; estados explícitos `BLOCKED_INPUT`, `FAILED`, `REVIEW_REQUIRED`, `INDEPENDENTLY_CHECKED`; no responder éxito con valores por defecto. Reportes deben incluir procedencia y advertencias.

Ver [ARQUITECTURA_INTEGRACION_ESTRUCTURAL.md](./ARQUITECTURA_INTEGRACION_ESTRUCTURAL.md) para límites de módulos y [PLAN_PRUEBAS_ESTRUCTURALES.md](./PLAN_PRUEBAS_ESTRUCTURALES.md) para gates de aceptación.
