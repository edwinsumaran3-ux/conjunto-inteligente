# Matriz de funcionalidades BIM e ingeniería estructural

Estados: **Existe** = hay implementación identificada; **Parcial** = hay flujo relacionado pero no cubre el requisito profesional completo; **Falta** = no se encontró implementación en el producto inspeccionado; **Referencia** = existe solamente en un repositorio externo.

| Capacidad | Conjunto Inteligente actual | Referencias externas | Falta para cumplir el prompt |
|---|---|---|---|
| Carga IFC, persistencia por tenant, GlobalId y versiones | Parcial/Existe: importación, entidades IFC, relaciones, nodos y bindings | HyperFrame no es un IFC CDE | Validación de equivalencia y ciclo de edición/sincronización IFC completo |
| Visualización IFC 3D y selección de propiedades | Existe: `web-ifc`, `three`, propiedades y relaciones IoT | HyperFrame tiene editor 2D y vista 3D propios | Modelo analítico estructural vinculado y selección estructural editable |
| DXF/DWG a IFC | Parcial: preflight y conversión a IFC4 preliminar; inferencias/exclusiones quedan advertidas | HyperFrame lee/escribe DXF; etacad/rebardxf generan DXF | DXF arquitectónico no produce diseño estructural calculado |
| Auditoría/preparación IFC estructural | Existe: inventario de clases y metadatos estructurales | No equivale a cálculo en ninguna biblioteca de dibujo | Secciones, conectividad, cargas y comprobaciones estructurales |
| Ejes, niveles, vigas, columnas, losas como modelo de análisis | Falta como motor estructural editable; algunos tipos IFC se importan/visualizan | HyperFrame sí tiene modelo estructural y solver propios | Modelo de ingeniería canónico y mapeo IFC persistente |
| Análisis matricial, fuerzas y desplazamientos | Falta | HyperFrame tiene pórtico 3D, solver skyline, modal/P-Delta | Motor jurisdiccional validado y pruebas de referencia independientes |
| Diseño y normativa estructural | Falta. La elección Colombia/Perú corresponde al costeo, no a cálculo estructural | HyperFrame implementa NBR; no NSR/RNE. etacad/rebardxf dibujan datos | Paquetes de normas por país/edición, hipótesis e informe auditable |
| Armaduras calculadas y 3D | Parcial: el IFC puede contener armaduras y la auditoría cuenta su presencia | HyperFrame calcula/detalla dentro de su alcance; etacad/rebardxf dibujan/dimensionan distribución a partir de datos | Diseño validado, anclajes/solapes, identificadores, cantidades y revisión |
| DXF de planos estructurales | Falta en la plataforma actual | HyperFrame, etacad y rebardxf generan dibujos DXF en sus respectivos alcances | Generación desde un diseño aprobado, capas, cotas, versiones y QA |
| Metrados y presupuesto | Parcial/Existe: Qto IFC y respaldo geométrico, cantidades y reglas de costeo por país | Los repositorios de detalle pueden producir cuantías a partir de datos provistos | Metrado de estructura y acero desde diseño aprobado; separar medido/paramétrico |
| Sensores y telemetría | Existe: simulador etiquetado y pasarela física autenticada; nodos, puntos, series y anomalías | No aportan integración de sensores al sistema del cliente | Ubicación estructural validada, asociación por GlobalId y commissioning en sitio |
| Memoria estructural y aprobación profesional | Falta para cálculos; existen informes de takeoff y auditorías preliminares | HyperFrame tiene reportes bajo sus normas, pero validación independiente pendiente | Memoria de cálculo trazable y revisión/firmas según jurisdicción |
| Cimentaciones y suelo-estructura | Falta en el producto estructural | HyperFrame contiene módulos NBR/geotécnicos; rebardxf/etacad dibujan entradas | Geotecnia y diseño local con ensayos, modelos y validación de ingeniero |

## Conclusión

**No está terminada la meta del prompt.** La plataforma ya cubre una base útil de BIM operativo, IFC, visor, conversión preliminar, cantidades, informes y gemelo IoT. La mejora reciente es una auditoría de preparación, no ingeniería estructural. La principal brecha es un modelo estructural editable y validado que conecte datos de entrada, cálculo local, armaduras, planos y trazabilidad IFC.

La conversión automática desde DXF arquitectónico debe seguir identificada como borrador; no puede generar cargas, secciones, armaduras o cimentaciones por inferencia.

Referencias del producto: [BIM_IMPORT_PIPELINE.md](./BIM_IMPORT_PIPELINE.md), [STRUCTURAL_BIM_INTEGRATION.md](./STRUCTURAL_BIM_INTEGRATION.md), [IoT_SIMULATOR.md](./IoT_SIMULATOR.md). Inventario source-level: [INVENTARIO_REPOSITORIOS.md](./INVENTARIO_REPOSITORIOS.md).
