# Matriz inicial de brechas estructurales para Colombia

Estado: auditoria documental y de codigo; no certifica disenos ni interpreta un
proyecto particular. La generacion de IFC y presupuesto permanece habilitada
como borrador, aunque haya verificaciones estructurales pendientes.

## Matriz

| ID / prioridad | Referencia por revisar | Datos de entrada necesarios | Estado actual en el repositorio | Accion pendiente | Validacion | IFC / presupuesto |
|---|---|---|---|---|---|---|
| N-01 / P0 | Decreto 926/2010 y modificaciones; transicion de licencias | Municipio, uso, fecha y estado de licencia, intervencion nueva/existente | El motor v2 permite fijar una etiqueta preliminar ACI/ASCE, pero no resuelve la version reglamentaria aplicable al proyecto | Agregar perfil de jurisdiccion/version como dato del proyecto; no llamarlo cumplimiento hasta validar su resolucion | Profesional estructural y responsable de licenciamiento | Sin bloqueo; registrar pendiente en informe |
| N-02 / P0 | NSR Titulo B, B.2.3-B.2.4; especialmente combinaciones de resistencia | Casos D, F, T, L, H, Lr, G, Le, W, E; alternativas y signos | `structural_engine` tiene formulas B.2.4-1 a B.2.4-7; ahora muestra roles ausentes, exige D y rechaza reduccion de L sin elegibilidad. No comprueba que casos ausentes sean cero/no aplicables | Proveer formularios de roles y direcciones; agregar decision explicita de aplicabilidad; validar cada alternativa y signos | Profesional estructural | Sin bloqueo; marcar alcance incompleto |
| N-03 / P0 | NSR Titulo A, A.2, A.3, A.4 y A.6 | Localizacion, amenaza, perfil de suelo, grupo de uso/importancia, sistema, R, regularidad, geometria y diafragmas | Hay campos de zona/sitio en el request v2, pero el motor declara que no calcula sismo; el solver lineal no calcula espectro ni deriva normativa | Implementar obtencion/registro de parametros, analisis sismico aplicable, combinaciones direccionales y revision de derivas; exigir casos de referencia | Profesional estructural | Sin bloqueo; exportar IFC preliminar y marcar estructura por validar |
| N-04 / P0 | NSR Titulo B, B.3, B.4 y B.6 | Uso/ocupacion, cargas permanentes, vivas, cubierta, viento, nieve cuando aplique, equipos y particiones | v2 usa cargas simplificadas y solo publica combinaciones gravitacionales; no calcula W/E ni recibe S. El solver recibe cargas manuales sin validar su fuente | Capturar fuente, unidades, ubicacion, direcciones, tributacion y estado de validacion de cada caso; impedir usar datos asumidos como cargas completas | Profesional estructural | Presupuesto puede listar cantidades/precios sin certificar cargas |
| N-05 / P0 | NSR Titulo C: C.3-C.5, C.7-C.11, C.15, C.21 | NTC de materiales, f'c, fy, seccion, refuerzo real, recubrimiento, exposicion, demanda y sistema de disipacion | Vigas y columnas v2 usan ACI 318-19 simplificado; no son motor NSR-10. Columna existente es axial; chequeo P-Mx-My anadido usa motor upstream ACI 318-25, aislado | Reimplementar/validar resistencia, cuantias, anclajes, cortante, torsion, confinamiento, detallado sismico y combinacion biaxial; validar casos numericos | Ingeniero estructural colombiano | IFC borrador puede conservar entidades/propiedades sin marcar diseno aprobado |
| N-06 / P1 | NSR Titulo F (acero estructural) y normas de materiales referenciadas | Grado, norma de producto, seccion, longitud no arriostrada, conexiones, demanda y sistema | Endpoint de traccion simple usa referencias AISC; no hace diseno completo NSR Titulo F | No ampliar a diseno hasta mapear materiales, estabilidad, conexiones y resistencia a NSR F; separar el chequeo simple de una verificacion global | Ingeniero estructural | No bloquear IFC/presupuesto; mostrar alcance no cubierto |
| N-07 / P0 | NSR Titulo H y Titulo C.15; estudio geotecnico | Perfil estratigrafico, capacidad y definicion neta/bruta, nivel freatico, asentamientos, parametros de resistencia, cargas y momentos | Zapata v2 cuadrada/interior simplificada; `qa` no modela por si sola el estudio ni asentamientos, y se omiten varios efectos | Especificar semantica de parametros y conectar estudio geotecnico; revisar capacidad, asentamiento, estabilidad, punzonamiento, cortante, flexion y desarrollo | Ingeniero geotecnista + estructural | IFC y presupuesto siguen borradores; marcar cimentacion no validada |
| N-08 / P0 | Ley 400/1997, Ley 1796/2016, NSR Titulo I y tramite de licencia | Identidad y habilitacion profesional, independencia cuando aplique, areas/umbrales, firmas y documentos | El flujo guarda DRAFT y evidencia de hashes. No debe tratarse como firma/autorizacion ni como decision automatica de si aplica revisor/supervision | Mantener etapas separadas: borrador, revision, firma y documentos de licencia; no inferir habilitacion legal solo por identidad en ERP | Titular del proyecto y profesionales responsables | IFC/presupuesto borradores permitidos; no habilitan construccion |
| N-09 / P1 | Trazabilidad de memoria, planos y especificaciones | Version de norma, entradas, unidades, fuentes, supuestos, modelo, motor, autor y revisiones | Se guardan JSON, DXF, memoria y hash; faltan algunas entradas de cargas/estudios y version de fuente normativa como datos estructurados | Agregar manifiesto de calculo y trazabilidad por dato; propagar estados al IFC, memoria y presupuesto sin bloquear exportacion | Profesional revisor | Preservar exportacion; emitir estado `BORRADOR / REVISION PENDIENTE` |
| N-10 / P1 | Cantidades/costos IFC y reglas de presupuesto | Unidades IFC, origen de cantidad, catalogo, fecha/region, moneda, partidas excluidas y reglas de medicion | El flujo IFC y presupuesto informa estimacion preliminar, faltantes y supuestos; es independiente de aprobar el calculo estructural | Mantener controles de cobertura, fuente de precio y partidas no modeladas; no presentar costo como contractual ni deducir cumplimiento estructural | Costos/obra y responsable BIM | Mantener generacion habilitada |
| N-11 / P0 | Validacion de software de ingenieria | Casos manuales independientes, tolerancias, unidades, limites y resultados esperados | Hay pruebas unitarias y pruebas simples del solver; no son validacion general de estructuras ni equivalen a calibracion NSR | Obtener ejemplos revisados por profesional para cargas, marco, deriva, columnas, vigas, conexiones y zapatas; automatizar regresion | Ingeniero estructural/geotecnista | No afecta entregables preliminares |

## Orden de trabajo propuesto

1. Acordar los datos de proyecto y el catalogo de casos de carga (N-01 a N-04).
2. Validar primero el motor de analisis y combinaciones con casos de referencia
   (N-02, N-03 y N-11).
3. Validar elementos de concreto y acero por separado (N-05 y N-06).
4. Integrar geotecnia/cimentaciones y responsabilidades de revision (N-07 y
   N-08).
5. Completar manifiesto y propagar estados a artefactos (N-09); conservar IFC y
   presupuesto como borradores disponibles (N-10).

## Fuentes oficiales base

- [Decreto 926 de 2010 y texto NSR-10, Normograma de Cancilleria](https://www.cancilleria.gov.co/normograma/compilacion/docs/decreto_0926_2010.htm)
- [Normativa NSR-10, MinVivienda](https://www.minvivienda.gov.co/normativa?search_api_fulltext=nsr+10)
- [Decreto 1401 de 2023, MinVivienda](https://www.minvivienda.gov.co/normativa/decreto-1401-2023)
- [Decreto 1580 de 2023, MinVivienda](https://www.minvivienda.gov.co/normativa/decreto-1580-2023)
- [Ley 400 de 1997, Gestor Normativo de Funcion Publica](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=336)
- [Ley 1796 de 2016, Gestor Normativo de Funcion Publica](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=78234)

La matriz es un mapa inicial: la aplicabilidad de secciones, transiciones y
responsabilidades debe confirmarse para el proyecto y la licencia concretos.
