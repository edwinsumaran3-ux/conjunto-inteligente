# Registro de validación de la auditoría estructural

Fecha de revisión: 13-12-2026. Este registro distingue comprobación del código local, declaraciones de upstream y validación profesional.

| Elemento | Evidencia | Estado |
|---|---|---|
| Suite backend digital_twin | `pytest backend/app/modules/digital_twin/tests -q`: 92 passed, 2 skipped | Pasó en la validación reciente; no valida un cálculo de estructura |
| Frontend BIM API | TypeScript `typecheck`; `vitest run bim/src/api.test.ts`: 25 passed | Pasó en la validación reciente |
| IFC readiness | Pruebas de inventario, IFC inválido y endpoint tenant-scoped | Pasó en la validación reciente |
| Contrato de entradas IFC v2 | Pruebas propuestas de unidades, GlobalId, placement, entidades de carga/apoyo y bloqueo de cálculo | Implementación recién aplicada; ejecutar el comando de pruebas antes de declarar aprobado |
| Build frontend BIM | `build:bim` pasó en la validación resumida previa; advertencia conocida de bundle IFC grande | Último resultado conocido satisfactorio; no se volvió a ejecutar en esta auditoría |
| Repositorios upstream | Se revisaron código fuente, manifests, tests, README, LICENSE y limitaciones en commits fijos | Inspección documental/source-level; sus suites no se ejecutaron |
| Comparación de motor estructural | No hay motor estructural local identificado; no se corrieron modelos de cálculo | Pendiente |
| Normativa Colombia/Perú | No se encontró motor/configuración local de diseño estructural NSR/RNE; costeo por país no equivale a normas de cálculo | Pendiente, requiere fuentes oficiales y revisión de ingeniería |
| Despliegue local | Existe `compose.dev.yml`; `docker compose -f compose.dev.yml ps` no pudo conectar porque Docker Desktop/Linux engine no está disponible | No se confirmó runtime ni UI desplegada |
| Modificaciones de esta auditoría | No se modificó código ni archivo existente; el paquete de informes se agrega como documentación nueva | Conforme al gate del prompt |

## Observaciones de evidencia

- HyperFrame declara un motor amplio bajo NBR y pruebas automatizadas; `VALIDATION.md` reconoce que falta comparación independiente. README y validación tienen referencias a versiones/conteos diferentes. Ningún resultado de upstream se ha reproducido aquí.
- etacad tiene pruebas y fixtures DXF; su propósito es crear dibujos a partir de dimensiones/armaduras de entrada. Sus funciones futuras de cimentación no están integradas en el producto.
- rebardxf incluye pruebas de geometría, DXF, quantías y casos de cimentación; README y limitaciones aclaran que no diseña As, anclajes ni solapes. Sus tests no garantizan aplicabilidad normativa o certificación.
- El estado de la API de preparación `PRELIMINARY_REVIEW_REQUIRED` es una advertencia de revisión, no un resultado de seguridad.

## Pendientes bloqueantes antes de presentar cálculo profesional

Jurisdicción/edición confirmada, documentos oficiales, entradas estructurales validadas, motor con benchmarks independientes, conjunto de edificios de referencia, controles de no pérdida IFC, firma/revisión de ingeniería y pruebas E2E en ambiente autorizado.
