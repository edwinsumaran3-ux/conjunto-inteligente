# Auditoría e integración del maestro SAP de Obra

**Corte de revisión:** 28 de diciembre de 2026.
**Alcance:** revisión de adjuntos, plantilla y exportación IFC. No certifica el cumplimiento NSR-10 de una edificación.

## Resultado

El HTML adjunto es una demostración autónoma: conserva valores en `localStorage`, precarga perfiles de ejemplo y no escribe en el maestro Excel ni en el backend. Sus fórmulas son parciales y la confirmación local no es firma profesional.

El archivo `SAP-Obra-maestro.xlsx` aportado posteriormente es el formato canónico. Sus datos llenos son **referenciales**; la plantilla, fórmulas y aplicaciones son reutilizables para proyectos de hasta 10 pisos. El nombre del proyecto queda por diligenciar. La presentación PDF y la guía explican el flujo y sus límites, pero no aportan datos validados de un proyecto.

## Cambios integrados

Se creó [`SAP-Obra-maestro_plantilla_universal.xlsx`](SAP-Obra-maestro_plantilla_universal.xlsx) a partir del adjunto, conservando sus 35 hojas y fórmulas.

- Se sustituyó la marca `Casa CS-05` por `[NOMBRE DEL PROYECTO]` y se agregó el campo de nombre en `PROYECTO`.
- `INICIO` advierte que los valores precargados son referenciales. Las observaciones precargadas en `PENDIENTES` quedaron marcadas como ejemplos que deben confirmarse por proyecto.
- Las reservas ya no participan en los totales: se retiraron de `INICIO!B12:D12` y `PRESUPUESTO!F146`. Se agregó `RESERVADOS` para anotar omisión, motivo, condición para levantarla, valor incluido en cero y `NO` en suma.
- La exportación usa la plantilla SAP de Obra. Los elementos sin precio o pendientes de aprobación se registran como `RESERVADO`, con motivo; no se crea una hoja `PRESUPUESTO_IFC`.
- Se retiraron las plantillas de salida anteriores del módulo de reporting. El IFC y los metrados continúan como borradores trazables.

El exportador no sustituye una cotización ni un diseño firmado. El libro conserva las fórmulas existentes, pero el recálculo y QA deben ejecutarse al abrir cada copia de proyecto con una aplicación compatible.

## Hallazgos que cambian la integración

1. **No trasladar valores del HTML al maestro.** Sus perfiles incluyen valores por defecto y entradas de ejemplo sin documento, fecha ni autoría. En particular, `Ct=0.047` y `α=0.90` no son universales: la expresión de periodo aproximado NSR depende del sistema estructural seleccionado. El Título A presenta valores diferentes de `Ct` y `α` según sistema. [NSR-10, A.4.2 en SUIN](https://www.suin-juriscol.gov.co/imagenes/27/12/2021/1640636078782_3871-10684.pdf#page=107)

2. **La hoja COMBOS no es una envolvente estructural completa.** La guía indica que trabaja un efecto escalar por fila y exige contrastar con el modelo ETABS/SAP2000. En la copia maestra, sus entradas no representan todos los roles de carga (`F`, `T`, `H`, `G`, `Le`) ni resuelven por sí solas acciones ausentes, signos, direcciones y casos alternativos. El registro nuevo evita que esas ausencias se oculten como cero; aún falta extender o importar el análisis completo.

3. **Datos dinámicos y derivas son manuales.** `SISMO_PRO` admite doce modos y recibe periodos/masas exportados; la guía pide al menos 90 % acumulado por dirección. `DERIVAS_PRO` necesita datos del modelo, piso por piso, con hipótesis compatibles de `Fs`, `R`, torsión y P-Delta. El Excel no valida que la exportación pertenezca al mismo modelo, fecha o revisión.

4. **Las verificaciones de elementos no cubren todo el edificio.** La guía aclara que las hojas VIGA, COLUMNA_PM/PM40 y ZAPATA se aplican a elementos seleccionados; `ZAPATA_2D` conserva estados informativos y aproximaciones. No extrapolar un elemento crítico al inventario completo ni tomar un `CUMPLE` aislado como aprobación.

5. **El QA de la versión actual falta.** La guía señala que el recálculo del libro inspeccionado está pendiente y distingue el historial de `QA_FASE1` de pruebas ejecutadas en la versión actual. Por eso `PRUEBAS_QA` de la plantilla no demuestra que la copia del proyecto ya haya sido recalculada.

6. **Geotecnia debe tener identidad y alcance.** `PROYECTO` ya tiene un SI/NO para estudio de suelos, y ZAPATA contiene `qa`, `Es`, `ν`, agua/asiento y otros parámetros. Eso no acredita que el informe sea del predio, esté vigente o corresponda a las cargas y cimentación modeladas. El formulario no debe usar su `qa` precargada como dato real.

7. **El presupuesto necesita datos y correspondencia por proyecto.** `PRECIOS`, `EXPLOSION`, `COMPRAS` y las hojas IFC dan cabida a cantidades y recursos. Registrar municipio, fecha de precios, fuente/cotizaci?n, tratamiento de IVA, AIU/desperdicios y alcance. Las partidas inferidas/no aprobadas se registran en `RESERVADOS` y quedan fuera del costo principal.

8. **Revisión independiente depende del predio.** Ley 1796 usa si el predio o los predios permiten superar 2.000 m², e incluye la posibilidad de ampliaciones; el área IFC construida hoy no es el único dato. La ley también prevé revisión por profesional distinto e independiente y supervisión técnica independiente según el supuesto aplicable. [Ley 1796 de 2016, arts. 3–6](https://www.funcionpublica.gov.co/eva/gestornormativo/norma_pdf.php?i=78234)

9. **No congelar una interpretación de credenciales sin validar.** El software tiene un flujo que pide identidad verificada, pero MinVivienda informa que el Registro Único Nacional de Profesionales Acreditados aún no está en funcionamiento y que actualmente no se exige bajo ese mecanismo. Mantener trazabilidad de tarjeta profesional, rol, experiencia/alcance y firma, y validar la regla vigente con responsable jurídico/estructural. [MinVivienda: acreditación profesional](https://minvivienda.gov.co/node/46744)

10. **Consolidación normativa.** El portal de MinVivienda publica como modificatorios de NSR-10, entre otros, los decretos 1711/2021, 1401/2023 y 1580/2023; este último corrige un yerro del 1401. La página lista también el 926/2010, 340/2012 y 945/2017. No tratar las copias de títulos de 2010 ni el HTML como texto consolidado vigente. Hay que conservar el decreto y anexo aplicable a cada regla y fecha de vigencia. [Normativa NSR-10 de MinVivienda](https://www.minvivienda.gov.co/normativa?search_api_fulltext=nsr+10), [Decreto 1401/2023](https://minvivienda.gov.co/normativa/decreto-1401-2023)

## Qué falta obtener para diligenciar el maestro real

Prioridad para comenzar una copia de proyecto:

1. **La copia maestra diligenciada del proyecto** (y confirmar si el archivo vigente es `Maestro_SAP_Obra_CS05.xlsx` o el `11_Estructuras_NS10...xlsx` citado en la guía). No incluyas claves de API, `.env` ni certificados privados.
2. **Predio y uso:** municipio, dirección/coordenadas, uso/grupo, niveles/alturas, norma urbanística y área máxima potencial construible; si hay varios predios o etapas, identificar el conjunto.
3. **Planos y análisis estructural:** planos arquitectónicos y estructurales firmados, sistema y disipación, modelo ETABS/SAP (archivo/exportaciones con versión), cargas por piso, periodos/masas, cortantes, derivas, torsión, P-Delta, demandas por elemento y casos W/E con signos/direcciones.
4. **Estudio geotécnico:** PDF completo del predio, fecha, firma/profesional, perfil, nivel freático, capacidad portante (neta/bruta), parámetros de asentamiento y recomendaciones de cimentación.
5. **Presupuesto:** IFC vigente, alcance real, catálogo/cotizaciones con fecha y municipio, moneda/IVA, AIU, desperdicios, mano de obra/equipos y partidas que no están modeladas. Separar lo inferido o no diseñado.
6. **Responsables y trámite:** diseñador, geotecnista, revisor independiente si aplica, supervisor y documentos de licencia/ocupación. Para el umbral de 2.000 m², sustentar el área potencial y las ampliaciones.
7. **Cotejo normativo:** confirmación del ingeniero sobre los textos y decretos aplicables al proyecto, sobre todo Títulos A, B, C, F y H; reglas municipales de microzonificación; y correspondencia entre cada ecuación de Excel y su fuente vigente.

## Decisión de integración

Usar el Excel maestro como captura canónica y registro técnico-presupuestal. Mantener el HTML solo como referencia visual hasta que se diseñe una conexión explícita y con control de versiones. No copiar al maestro cálculos o valores precargados del HTML. Al recibir la copia real y sus fuentes, se puede completar la trazabilidad, auditar fórmulas/QA de esa versión y decidir qué celdas o importaciones automatizar sin cerrar la creación del IFC ni del presupuesto borrador.
