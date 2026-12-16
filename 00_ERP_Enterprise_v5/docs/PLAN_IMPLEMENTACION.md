# Plan de implementación por etapas

Plan elaborado después de auditar las fuentes y el código existente. **No se implementan ahora motores de cálculo ni se modifica código existente**; primero se espera aprobación del alcance y de los responsables de ingeniería.

| Etapa | Trabajo | Criterio de salida |
|---|---|---|
| 0. Auditoría y línea base | Inventario, licencias, funcionalidades, arquitectura, modelo, pruebas, registro y API. Mantener documentación anterior. | Los nueve documentos de esta entrega; aprobación de brechas y prioridades. |
| 1. Contrato estructural y gobernanza | Definir jurisdicción/edición, usos, datos mínimos, responsables, estados, unidades y formatos de entrada. Obtener normas/documentos oficiales y revisión de ingeniero habilitado. | Especificación firmada; lista de exclusiones; matriz de requisitos por país. |
| 2. Modelo geométrico estructural | Modelo versionado de ejes/niveles/miembros/secciones/materiales/apoyos, mapeado a IFC GlobalId; validación y trazabilidad; sin análisis aún. | Pruebas de unidades, ubicación, conectividad, GUID, importación y no pérdida del IFC origen. |
| 3. Prototipo de análisis limitado | Seleccionar un alcance pequeño explícito (por ejemplo, pórtico 2D elástico lineal) y decidir motor propio, HyperFrame aislado o motor externo. | Casos conocidos, equilibrio, convergencia/singularidad, contraste independiente y revisión técnica aprobados antes de ampliar. |
| 4. Análisis por jurisdicción | Cargas/combinaciones y análisis definidos por módulos de norma separados; reportar fórmula, valores de entrada, unidades, hipótesis y edición. | Dataset de referencia oficial/profesional y comparación independiente documentada para cada método. |
| 5. Diseño y armaduras | Verificación de elementos, detalle de barras, anclajes/solapes, cantidades y estados de revisión; no producir detalle ejecutable hasta aprobación. | Cálculo inverso/anchors, congestión/geometría, verificación de cuantías y revisión profesional. |
| 6. Planos CAD | Plantas, cortes, detalles y planillas DXF desde diseño aprobado; capas, unidades, escalas, cotas, cajetín, revisiones y generación reproducible. | Roundtrip/lectura en herramientas CAD, límites de entidades, no omitir DIMENSION/HATCH en silencio. |
| 7. Interoperabilidad IFC | Exportar nueva versión derivada preservando arquitectura; asociar estructurales, propiedades, material, GlobalId y relaciones; comparar IFC de entrada/salida. | Pruebas de no pérdida, IDS/validación, cantidades y geometría independientes. |
| 8. Cantidades/documentación | Conectar resultados aprobados al takeoff y reportes; distinguir IFC medido, geometría derivada, parámetros y precios. | Reconciliación cantidades, units, sumas y reportes con fuente/hash. |
| 9. Gemelo digital | Proponer, revisar e instalar sensor por elemento/ubicación; conectar telemetría de prueba y pasarela física; mantener estados simulados/físicos separados. | Commissioning in situ, calibración, vínculo persistente y pruebas de ingestión/alertas. |
| 10. Validación de producción | Pruebas regresión, permisos tenant, carga, migraciones, backups, observabilidad, documentación API y gates para publicación. | Registro de validación aprobado; piloto firmado; despliegue y rollback probados. |

## Prioridad recomendada

Después de aprobar, empezar por **contrato de datos + validación geométrica/mapeo IFC**, no por una caja negra de cálculo. La auditoría estructural existente es útil como preflight, pero no se debe ampliar a “aprobado” sin verificar cargas y diseño. Luego ejecutar un prototipo pequeño con referencias analíticas e independientes.

## Decisiones que requieren aprobación

1. País piloto inicial: Colombia/NSR o Perú/RNE. No mezclar reglas.
2. Alcance inicial de elementos y tipología; definir si materiales/acciones los aporta profesional o documento.
3. Motor: referencia/port aislado frente a desarrollo independiente; qué resultado se considera aceptable.
4. Criterios de validación y revisores profesionales responsables.
5. Política sobre documentos/código MIT, dependencias y separación de servicios.

No se han estimado fechas de entrega: faltan estas decisiones, fuentes normativas oficiales y datasets aprobados.
