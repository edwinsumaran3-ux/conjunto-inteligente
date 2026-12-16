# Plan de pruebas estructurales

Plan futuro; esta auditoría no ejecutó cálculos estructurales ni validó los resultados de terceros. Cada prueba que implique seguridad requiere hipótesis y tolerancias definidas/revisadas por ingeniería.

| Área | Pruebas mínimas | Evidencia/criterio |
|---|---|---|
| Geometría | Secciones, ejes, niveles, miembros, conectividad, offsets, transformación local/global, geometría degenerada | Casos analíticos unitarios; errores y unidades explícitos |
| IFC | Roundtrip, GlobalId únicos/estables, relaciones, placements, Qto, materiales, coordenadas, esquema y propiedades | Archivo fuente preservado; comparación antes/después; reporte de pérdidas |
| Unidades | m/mm, kN/N, MPa/Pa, áreas/volúmenes, bases de carga | Conversión única, dimensional analysis y ensayos de ida/vuelta |
| Estática | Reacciones = fuerzas aplicadas; equilibrio de momentos; simetría y superposición en rango lineal | Soluciones cerradas y residuos con tolerancia acordada |
| Solver | Matrices simétricas, singularidad, apoyos insuficientes, condicionamiento, estabilidad numérica | Casos SPD/singulares; error no se maquilla como resultado |
| Desplazamientos/esfuerzos | Viga simplemente apoyada/empotrada, marco simple, deformada y diagramas N/V/M | Comparación con solución analítica; unidades/convención publicadas |
| Modal/P-Delta | Autovalores conocidos, masa modal, direcciones, estabilidad y convergencia | Benchmarks reproducibles; rechazo ante no convergencia |
| Normativa y diseño | Casos numéricos de cada verificación de material, resistencia, servicio, acero, cimentación | Referencia oficial/manual revisada; revisión independiente por país/edición |
| Armaduras | Separación, recubrimiento, anclaje, solape, doblez, longitudes de corte, cantidades y conflictos | Cálculo manual/benchmark, barras dentro del concreto y sin ocultar casos no calculados |
| DXF | Entidades/capas, cotas, escalas, escritura/lectura, versiones, caracteres, cajetín y planillas | Validar con ezdxf y lector CAD independiente; no omitir entidades sin error |
| Cuantificaciones | Conteo de acero, concreto, encofrado; Qto frente a geometría; estimado frente a medido | Reconciliar por GlobalId, redondeo documentado y estado de cada dato |
| Sensores | Asociación elemento-GUID, ubicación/coordenadas, unidad, estado simulado/físico, replay/idempotencia | Aislar muestras sintéticas; validar gateway, tenant y commissioning |
| Seguridad/regresión | Tenant scope, autorización, límites archivos, rollback, concurrencia, idempotencia y migraciones | API/integración/E2E; datos existentes y modelos de arquitectura no alterados |

## Criterios de aceptación

- Los resultados incluyen input hash, versión de motor, norma/edición, casos, parámetros, unidades, fórmula/método, advertencias y estado.
- Un fallo de parseo, ausencia de datos o solver no convergente no produce una salida con apariencia de cálculo correcto.
- Mantener casos golden versionados y no usar el IFC generado automáticamente como único benchmark.
- Contrastar con soluciones cerradas y un software independiente / profesional; registrar diferencias y causas.
- No habilitar “apto para construcción”, certificación o liberación de planos sin proceso profesional establecido.

## Estado actual de pruebas

El producto tiene pruebas para conversión DXF/IFC, geometría IFC, ingestión, takeoff y readiness. El contrato estructural v2 añadió casos focalizados para unidades, placement, GlobalId, cargas, apoyos y bloqueo explícito de entradas. En la última validación del workspace de esta sesión, 6 pruebas del módulo structural-readiness pasaron, el typecheck pasó y 25 pruebas del cliente BIM API pasaron. Esto valida el software probado, no cálculos estructurales. Las suites de HyperFrame, etacad y rebardxf se inspeccionaron, pero no se ejecutaron.
