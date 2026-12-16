# Modelo de datos BIM estructural propuesto

Este es un contrato conceptual para revisión; **no** se crearon tablas ni migraciones en esta auditoría. Debe añadirse sin reemplazar las tablas existentes de gemelo, CDE, IFC y telemetría.

## Contrato observado actualmente

El reporte `/structural-readiness` en versión `structural-readiness-v2` declara únicamente hechos encontrados en el archivo IFC:

- versión de esquema, unidades de longitud/área/volumen y escala a unidades SI cuando están asignadas;
- cantidad de elementos estructurales, cobertura de cantidades, materiales, `GlobalId` y `ObjectPlacement`;
- conteos de modelos de análisis, grupos/casos/cargas, items/conexiones estructurales y condiciones de borde disponibles en el esquema;
- una lista explícita de entradas requeridas y estado `BLOCKED_INPUTS_NOT_PROVIDED`, limitado a `STRUCTURAL_ANALYSIS_ONLY`.

Los valores ausentes se reportan como faltantes o desconocidos. El reporte no infiere secciones, rigideces, apoyos, cargas, combinaciones, jurisdicción o norma.
Este estado no bloquea la extracción de cantidades ni las propuestas de presupuesto. El perfil CS-05 aplica recetas deterministas declaradas y precios del catálogo elegido; no es un agente de IA ni sustituye un modelo estructural. Las cantidades supuestas, brechas de alcance y precios no disponibles deben permanecer identificadas en el resultado.

## Entidades actuales relevantes

La migración `migrations/sql/20261012_004_digital_twin_bim_schema.sql` ya define `twin_nodes`, `twin_model_versions`, `twin_bindings`, `twin_devices`, `twin_points`, `twin_ifc_entities`, `twin_ifc_relations` y contexto espacial. Las entidades IFC guardan `express_id`, tipo, `global_id`, propiedades y `node_id`; los bindings permiten enlazar GUID IFC con nodos operativos. Las migraciones posteriores guardan ejecuciones y cantidades de takeoff.

## Extensión propuesta

| Registro lógico | Campos mínimos | Relaciones/reglas |
|---|---|---|
| `structural_model_version` | tenant, model_version fuente, versión, hash, unidad SI, sistema/coordenadas, estado, origen, autor y timestamp | Inmutable; apunta al IFC original; no reemplaza `twin_model_versions` |
| `structural_grid` / `structural_level` | ID, nombre/código, geometría/coordenada, elevación y unidad de origen | Pertenecen a una versión estructural; coordenadas globales y locales explícitas |
| `structural_element` | ID persistente, tipo, `ifc_global_id` nullable, clase IFC, nivel/ejes, geometría, estado, fuente de cada dato | GlobalId es la asociación externa; express_id solo como referencia de esa versión |
| `section` / `material_assignment` | geometría y propiedades con unidades, norma/fuente y autor de aprobación | Sin valores inferidos por defecto; historial versionado |
| `support_condition` | elemento/nodo, GDL restringidos, rigidez opcional, fuente y revisión | No completar apoyos por “convención” automática |
| `load_case` / `load_assignment` | jurisdicción, edición, tipo, valor, vector, ubicación, unidad y fuente | Una carga atribuida siempre a documento/operador; combos separados por regla versionada |
| `analysis_run` | input hash, motor/versión, normativa/edición, parámetros, estado, warnings, timestamps | `PENDING/FAILED/REVIEW_REQUIRED/VALIDATED` claramente diferenciados |
| `analysis_result` | elemento/nodo, caso/combination, reacción/esfuerzo/desplazamiento, unidad, método | Referencia al run y a la versión exacta; nunca alterar el input |
| `reinforcement_design` / `bar_schedule` | elemento, marca, diámetro, cantidad, forma, longitud de corte, unidad, norma, fuente y revisión | Solo desde resultado de diseño con estado revisable; marca/bar ID estable |
| `drawing_package` | archivo, formato/versión DXF, unidades, escala, capas, cajetín, hash, revisión | Registra resultado origen y quién autorizó su emisión |
| `sensor_assignment` | GlobalId/elemento, variable, ubicación/coordenadas, unidad/rango, estado de instalación/calibración, procedencia | Un sensor propuesto no es físico; samples mantienen marca `simulated` o gateway físico |

## Procedencia y estados

Todo campo que afecte ingeniería requiere `source_type`, `source_ref`, `source_hash`, `entered_by`, `review_state` y `valid_from/version`. Estados propuestos:

- Datos de modelo: `IMPORTED`, `INFERRED_REVIEW_REQUIRED`, `PROVIDED`, `APPROVED`.
- Cálculo: `NOT_RUN`, `BLOCKED_INPUT`, `COMPLETED_UNVERIFIED`, `INDEPENDENTLY_CHECKED`, `PROFESSIONAL_REVIEWED`.
- Entregable: `DRAFT`, `IN_REVIEW`, `APPROVED_FOR_ISSUE`, `SUPERSEDED`.
- Sensor: `PROPOSED`, `SIMULATED`, `INSTALLED_UNVERIFIED`, `COMMISSIONED`, `RETIRED`.

No se debe convertir una inferencia de geometría, un sensor sintético o el inventario IFC en un estado de aprobación.

## Integridad

Claves tenant scoped, constraints de idempotencia, GlobalId único por modelo, unidades canónicas, control optimista/versionado, hashes reproducibles, integridad entre elemento↔IFC↔nodo↔sensor, historial append-only para resultados. La estrategia exacta de tablas/JSON debe decidirse con el esquema PostgreSQL real antes de cualquier migración.

El mapa actual está en `migrations/sql/20261012_004_digital_twin_bim_schema.sql`; ningún cambio a ese archivo forma parte de este entregable.
