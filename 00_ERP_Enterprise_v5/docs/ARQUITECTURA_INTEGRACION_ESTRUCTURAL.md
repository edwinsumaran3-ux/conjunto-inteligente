# Arquitectura de integración estructural propuesta

## Arquitectura actual observada

La base debe permanecer en `backend/app/modules/digital_twin`: ya integra modelos/versiones, ingestión IFC, DXF→IFC, revisión de metadatos, takeoff, nodos y bindings. El frontend BIM ya carga IFC con `web-ifc` y representa geometría con `three`. La base de datos conserva entidades IFC, relaciones, nodos, dispositivos, puntos y asociaciones por GlobalId. No se recomienda crear módulos duplicados con los nombres del prompt.

## Límites de módulos a incorporar, después de aprobación

| Responsabilidad propuesta | Ubicación conceptual | Interfaz principal |
|---|---|---|
| Modelo geométrico estructural | `digital_twin/domain/structural_model` | Modelo en unidades SI, ejes/niveles, miembros, secciones, materiales, apoyos y origen IFC |
| Validación BIM estructural | ampliar `structural_readiness` o extraer aplicación/domain separada | Diagnósticos tipados, trazabilidad de cada campo, sin emitir “cumple” por omisión |
| Adaptador IFC | `digital_twin/domain/ifc_structural_mapping` | IFC GlobalId ↔ structural element ID, transformaciones, relaciones, errores de mapeo |
| Motor de análisis (futuro) | servicio de dominio aislado `structural_analysis` | entrada versionada → casos de carga, combinaciones, análisis, reacción, fuerzas y desplazamientos con unidades |
| Diseño por norma (futuro) | reglas versionadas y segregadas por país/edición | datos de análisis + parámetros/criterios de norma → verificaciones y salida explicable |
| Armaduras/detalles | `reinforcement` y `structural_drawings` | Solo consumen resultados de diseño identificados y aprobados; exportan DXF/planillas con revisión |
| Takeoff estructural | integración con `takeoff` existente | Cantidades con método, fuente, estado, `GlobalId` y hash de versión |
| Gemelo digital | binding de IFC existente + telemetry existente | Sensor propuesto/instalado, coordenadas/nivel, variable/unidad, estado de instalación, muestras |

Los nombres son límites de responsabilidad, no una instrucción para crear carpetas vacías. Cada módulo se crea solo al tener código ejecutable, contrato, pruebas y call sites concretos.

## Flujo de datos previsto

1. Cargar modelo IFC/DXF con unidades y origen; conservar el archivo y hash fuente.
2. Validar ejes, niveles, coordenadas, clases IFC, GlobalId, propiedades y relaciones. DXF arquitectónico permanece como evidencia de arquitectura y no como modelo estructural calculado.
3. Crear una versión estructural derivada que referencia el modelo fuente, registrando la procedencia de cada elemento/campo.
4. Bloquear el análisis si faltan datos obligatorios (secciones, materiales, apoyos, cargas, condiciones de frontera o jurisdicción/edición, según el alcance).
5. Ejecutar por adaptador aislado; guardar entradas, motor/versión, normativa, unidades, resultados y advertencias.
6. Emitir armaduras y planos solo desde un resultado aprobado/revisado; no inferir barras a partir de geometría arquitectónica.
7. Exportar una versión IFC/DXF derivada y comparar con la original; preservar su contenido y relaciones existentes.
8. Asociar sensores a GlobalId/coordenadas verificadas; distinguir `proposed`, `simulated`, `installed`, `commissioned`.

## Requisitos transversales

- Tenant scope y permisos actuales en cada endpoint/escritura.
- IDs internos estables más `IfcRoot.GlobalId`; no usar `express_id` como identificador persistente entre versiones.
- Versionado inmutable del input y de resultados; idempotencia por versión, regla, jurisdicción y hash.
- Unidades en tipos/contratos, conversión única en bordes y rechazo de combinaciones dimensionalmente incompatibles.
- Nada de estados “aprobado/cumple” como valor por defecto.
- La arquitectura no impone adopción de HyperFrame; su motor es candidato de referencia sujeto a pruebas y aprobación.

No se ha aplicado esta arquitectura todavía. La auditoría e inventario actuales están en [MATRIZ_FUNCIONALIDADES_BIM.md](./MATRIZ_FUNCIONALIDADES_BIM.md); el contrato de datos está en [MODELO_DATOS_BIM_ESTRUCTURAL.md](./MODELO_DATOS_BIM_ESTRUCTURAL.md).
