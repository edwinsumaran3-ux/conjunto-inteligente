# Revisión de repositorios externos para fortalecer el proyecto

**Fecha:** 28 de diciembre de 2026
**Propósito:** decidir qué capacidades conviene adoptar, cuáles usar como referencia de validación y cuáles no integrar al producto.

## Conclusión

No recomiendo incorporar varios motores estructurales a producción en esta etapa. El repositorio ya trae un solver propio de pórticos, OpenSeesPy en `requirements.txt`, análisis modal y una opción P-Delta; además, IfcOpenShell ya está integrado. El mayor avance inmediato es ordenar y validar esas piezas, comprobarlas contra ejemplos publicados y cerrar la revisión de información IFC antes de calcular.

La mejor incorporación técnica para evaluar primero es un perfil IDS de entrega estructural con IfcTester. PyNite, Mento y XC pueden servir para comparar ejemplos de referencia en un proceso aislado. Ninguno debe convertirse automáticamente en fuente de reglas NSR-10.

## Estado observado en este repositorio

- `backend/app/modules/structural_engine` publica `POST /api/v1/structural/solve`; tiene solver propio, opción P-Delta, cálculo modal y un contraste opcional con OpenSeesPy.
- La respuesta sigue en `DRAFT` y requiere validación profesional. El endpoint de capacidades aún marca P-Delta como no disponible, mientras el esquema y el solver reciben `p_delta`. La descripción del análisis también dice primer orden. Hay que acordar exactamente qué hace esa opción, actualizar el contrato y probarlo antes de exponerla como capacidad.
- `structural_design_v2` ya conserva un flujo preliminar de elementos y una utilidad de interacción biaxial de columna aislada. Esa utilidad viene de un motor ACI 318-25 y el README advierte que no es una implementación validada de NSR-10 ni forma parte todavía de la ruta normal de diseño.
- `digital_twin` usa IfcOpenShell para leer IFC, unidades, geometría, niveles, propiedades y metrados. La versión fijada en `requirements.txt` es `ifcopenshell==0.9.0.post1`.
- Hay pruebas de solver y API, pero todavía conviene construir una suite de regresión de ingeniería con casos publicados, tolerancias, unidades, versión de norma y archivos de entrada identificados por hash.

## Evaluación de los diez repositorios

| Repositorio | Aporte posible | Encaje con lo existente | Recomendación |
|---|---|---|---|
| [PyNite](https://github.com/ICGH/PyNite) | Pórticos 3D lineales, P-Delta, cargas de miembro, combinaciones y placas. La URL indicada es un fork del proyecto JWock82/PyNite. | Se superpone al solver propio y a OpenSeesPy; no cubre por sí solo la verificación NSR-10. | Usarlo como comparador aislado para pórticos y placas en ejemplos controlados. Si se hace el spike, fijar commit del upstream, no el fork sin una diferencia necesaria. Mantener resultados en borrador. |
| [FoundationDesign](https://github.com/kunle009/FoundationDesign) | Verificaciones de zapatas aisladas excéntricas y combinadas: presión, flexión, cortante y punzonamiento. | El README limita el alcance actual a esas tipologías y usa Eurocódigo 2; el repo declara GPL-3. El módulo local ya incluye cimentación preliminar. | Comparar casos de zapatas con ejemplos publicados, fuera de producción. No trasladar factores Eurocódigo a NSR-10 ni copiarlo al backend sin revisión de licencia. |
| [Gmsh](https://gmsh.info/) | Geometría y mallado 1D/2D/3D, con API Python. | Es un generador de malla, no un solucionador NSR-10 ni un motor completo de diseño. Hoy el solver se centra en pórticos; falta una ruta de placas/muros y análisis de malla. | Posponer hasta que se aprueben elementos de placa/cáscara y un solver para usarlos. Revisar GPL y términos de distribución antes de empaquetar. |
| [concretekit](https://github.com/nicolasmorenoy/concretekit) | El README anuncia vigas, columnas, cimentaciones y NSR-10. | El mismo README muestra NSR-10 como `v0.2` en progreso; el repositorio visible tiene cuatro commits y no muestra releases. La afirmación de soporte no demuestra cobertura normativa ni validación independiente. | No depender de él para diseño colombiano por ahora. Auditar las rutinas, fuentes de cláusulas y pruebas contra la NSR consolidada si se evalúa como referencia. |
| [Mento](https://github.com/mento-calc/mento) | Diseño y chequeo de vigas, losas unidireccionales, secciones y algunos chequeos de cimentación; reportes y pruebas de ejemplos publicados. | Su README enumera ACI 318-19, Eurocode 2 y CIRSOC 201-25; no NSR-10. Sus columnas y punzonamiento aparecen en roadmap. Licencia MIT. | Buen candidato para contrastar vigas y secciones en los casos que comparte con el proyecto; mantenerlo como herramienta de benchmark, sin presentar sus resultados como cumplimiento NSR-10. |
| [EurocodePy](https://github.com/pcachim/eurocodepy) | Materiales, combinaciones, espectros y utilidades de secciones para Eurocódigos. | Es explícitamente Eurocódigo y su licencia de archivo es LGPL-3. No aporta reglas NSR-10. | Útil solo para comparación de una implementación Eurocódigo separada o ejemplos académicos. No usarlo para llenar cálculos NSR-10 ni mezclar factores entre normas. |
| [XC](https://github.com/xc-fem/xc) | FEA civil, análisis lineal/no lineal, estático/dinámico, fibra y elementos 1D/2D/3D. | Es un motor C++ con bindings Python, GPL-3 y compilación nativa; duplica buena parte de la función de solver y OpenSeesPy. No declara NSR-10 entre sus códigos. | Alto costo de integración. Reservarlo para contraste externo en modelos seleccionados si el solver actual no cubre una necesidad concreta. No incorporarlo al servicio de producción ahora. |
| [OSArch](https://github.com/OSArch) | Comunidad y ecosistema de BIM abierto; ayuda a encontrar flujos IFC, IDS, BCF y herramientas de autoría/revisión. | No es una biblioteca de cálculo estructural que se instale en este backend. Algunas herramientas del ecosistema tienen licencias distintas. | Aprovechar estándares y flujos de intercambio. Usar Bonsai como aplicación externa de revisión IFC, no como dependencia embebida del producto sin evaluar su GPL y operación. |
| [IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) | Lectura/escritura IFC, geometría, utilidades, IDS, BCF y herramientas de auditoría. | Ya está instalado y se usa en el flujo IFC. El proyecto upstream ofrece IfcTester para validar modelos con IDS y generar reportes JSON, HTML, ODS o BCF. IfcTester declara LGPL-3-or-later. | Prioridad alta: diseñar IDS propios para requisitos de intercambio del proyecto y evaluar IfcTester en un proceso controlado. IDS comprueba datos y estructura IFC; no calcula resistencia ni certifica NSR-10. |
| [pyNastran](https://github.com/pyNastran/pyNastran) | Lee, escribe y extrae datos de formatos Nastran como BDF, OP2 y OP4. | No es un solver y no es un importador directo de reportes ETABS/SAP2000. | Posponer. Solo tiene sentido si se decide aceptar análisis externos en formato Nastran y se define un mapeo de resultados con procedencia, unidades y casos. La licencia es BSD de 3 cláusulas. |

## Orden recomendado de trabajo

## Conclusión de auditoría para los servicios del producto

El servicio **Borrador** tiene una función válida y útil dentro del producto: recibir una propuesta, detectar qué información falta o qué debe corregirse y ayudar a preparar la siguiente entrega. No debe confundirse con una aprobación de diseño. Esta lectura coincide con el código auditado: el análisis IFC de preparación declara que es un inventario preliminar, devuelve `PRELIMINARY_REVIEW_REQUIRED` y señala que no ejecuta diseño estructural. También informa unidades, elementos, materiales, metrados y señales de cargas o apoyos ausentes. Por tanto, el Borrador puede seguir generando IFC y presupuesto preliminares aunque existan hallazgos; debe marcarlos, explicar su efecto y dejar pendientes/reservados visibles, sin sumarlos como cantidades confirmadas.

La pantalla de importación muestra cinco servicios con alcances diferenciados. La auditoría los interpreta así: **(1) Construir desde cero** crea propuesta y salidas preliminares; **(2) Convertir DXF existente** produce IFC borrador y preanálisis; **(3) DXF profesional desde cero** prepara planos para una propuesta ya aceptada; **(4) IFC profesional definitivo** recibe IFC y expediente; **(5) Gemelo digital** abre demo o incorpora activos reales con expediente autorizado. Por tanto, Borrador no es un único paso aislado: es la etapa de descubrimiento/corrección antes de contratar, completar o revisar el expediente de la etapa profesional.

Las palabras **“definitivo”**, **“firma”** y **“autorizados”** describen la intención del paquete comercial, pero el sistema solo puede afirmar estados que haya comprobado con evidencias vinculadas a la revisión. En el flujo implementado, los servicios 3 y 4 se etiquetan `FINAL_DRAFT`; las salidas mantienen `construction_authorized: false`; y el registro profesional no autentica ni infiere por sí solo una firma. Conviene conservar el nombre comercial si es necesario, pero añadir una aclaración visible: “entrega para revisión/expediente; el sistema no concede licencia ni autorización de obra”. Para el servicio 5, separar visual y técnicamente “demo comercial” de “activos reales autorizados”.

La separación de servicios ya aparece en `frontend/bim/src/serviceWorkflow.test.ts`: dos rutas `DRAFT`, dos `FINAL_DRAFT` y una ruta `DEMO_OR_AUTHORIZED`. En backend, varias respuestas de diseño fijan `construction_authorized: false`; el registro de validación profesional persiste un manifiesto, pero su docstring aclara que no autentica ni infiere por sí solo la firma. Esto es una base prudente, aunque todavía no demuestra una cadena de estados y evidencias común a todos los servicios. La etiqueta `DEMO_OR_AUTHORIZED` en particular mezcla dos situaciones distintas y se debe desdoblar.

### Flujo que debe quedar explícito

| Etapa/servicio | Qué hace | Qué entrega | Qué permite avanzar | Qué no debe afirmar |
|---|---|---|---|---|
| **Borrador / preflight** | Recibe geometría e información inicial; revisa estructura IFC, datos obligatorios, unidades, niveles, materiales, metrados, cargas/apoyos declarados y documentos pendientes. | IFC y formulario/presupuesto borrador; lista de hallazgos con evidencia, prioridad, responsable y acción. Las omisiones quedan `RESERVADO/PENDIENTE`, justificadas y fuera de subtotales confirmados. | Corregir y volver a cargar una revisión del proyecto. Un hallazgo no impide exportar el borrador. | Que hizo análisis/diseño NSR-10, que el modelo es construible o que hay autorización. IDS/IfcTester puede revisar requisitos de información IFC, no resistencia estructural. |
| **Revisión profesional** | Evalúa la revisión concreta del proyecto por disciplina y contra la base normativa adoptada, con insumos firmados y trazables. | Dictámenes, cálculos, planos, firmas y condiciones ligados a la versión exacta del IFC y sus archivos. | Solicitar correcciones o preparar expediente de entrega para los trámites que correspondan. | Que una casilla del software, una firma registrada sin validación suficiente o un cálculo aislado equivale a licencia/permisos o autorización legal de obra. |
| **BIM para construcción** | Publica el paquete coordinado tras completar las revisiones y evidencias exigidas para el caso. | Revisión publicada, documentos y matriz de aprobaciones con identificadores/versiones verificables. | Uso conforme al alcance y aprobaciones externas documentadas. | Que el servicio de Borrador es el que autoriza construir o que el programa reemplaza al profesional/autoridad competente. |
| **Gemelo digital** | Vincula el modelo publicado con lo ejecutado y con datos de activos/operación; gestiona cambios durante construcción y operación. | Estado separado de diseño, obra/as-built, puesta en marcha y operación, con vínculo al IFC y activos vigentes. | Actualizar operación y mantenimiento con información reconciliada en campo. | Que una demo o el diseño autorizado ya constituye un gemelo operativo fiel al construido. |

La pantalla actual ya ofrece las cinco tarjetas anteriores y conserva el principio de permitir comenzar con datos preliminares. El Borrador debe mostrar con claridad su lista de faltantes sin bloquear **Seleccionar DWG/DXF** ni **Ya tengo un IFC**; el paso siguiente puede ser corregir y volver a cargar o escoger una de las rutas profesionales. La selección de país/moneda es solo contexto del presupuesto y no debe interpretarse como selección automática de jurisdicción normativa o versión NSR.

### Qué falta implementar o cerrar

1. **Contrato común entre servicios (prioridad alta):** usar `project_id`, `model_version_id`, revisión, hash de cada archivo, jurisdicción, versión normativa, servicio de origen, estado de ciclo de vida y relaciones entre IFC, formulario maestro y presupuesto. Una corrección debe crear una nueva revisión y conservar la anterior; los hallazgos deben quedar vinculados a la revisión que analizaron.
2. **Estados sin ambigüedad:** conservar `DRAFT` para Borrador; definir estados diferenciados como `READY_FOR_PROFESSIONAL_REVIEW`, `UNDER_REVIEW`, `CORRECTIONS_REQUIRED`, `PROFESSIONALLY_REVIEWED`, `AUTHORIZATION_EVIDENCE_RECORDED`, `AS_BUILT_PENDING_COMMISSIONING` y `OPERATIONAL`. No usar `FINAL_DRAFT` ni `DEMO_OR_AUTHORIZED` como si fueran una autorización. Cada transición debe requerir evidencia y actor responsable.
3. **Hallazgos accionables:** estandarizar cada observación con código, severidad, disciplina, evidencia/ubicación, regla y versión, responsable, acción correctiva, estado y resolución. Separar bloqueantes para avanzar a revisión/publicación de advertencias informativas; ninguno bloquea exportar IFC/presupuesto borrador. El presupuesto debe distinguir cantidades confirmadas de estimadas e incluir reservas explicadas fuera de los totales.
4. **Puerta para uso constructivo:** verificar que las firmas, credenciales, documentos de diseño y aprobaciones requeridas sean verificables y correspondan al hash de la revisión publicada. El registro actual de validación sirve como rastro, pero no prueba por sí solo autoridad de construcción; faltan reglas de transición y evidencia documental asociada en todos los servicios.
5. **Gemelo digital fiel a obra:** agregar revisión as-built, control de cambios y desviaciones, identificadores persistentes de activos, puesta en marcha y procedencia de sensores. Mantener separados modelo de diseño, modelo aprobado, modelo construido y estado operativo.
6. **Validación de ingeniería e información:** usar IDS/IfcTester como complemento para requisitos de intercambio IFC; crear perfiles por etapa (borrador, revisión, publicación y as-built). Mantener por separado los cálculos estructurales y sus benchmarks, pues pasar IDS no es validar NSR-10.

### Decisión sobre repositorios a la luz de este flujo

La primera mejora útil para Borrador no es incorporar otro solver: es endurecer los contratos de información, los hallazgos y la trazabilidad de revisiones; luego evaluar IDS/IfcTester en modo reporte para que los requisitos de IFC alimenten la lista de faltantes. PyNite, XC, Mento y FoundationDesign quedan como comparadores aislados de casos, nunca como aprobación automática NSR-10. Gmsh se justifica solo cuando exista un alcance aprobado de elementos de placa/cáscara y un solver que los use. Esta prioridad aprovecha IfcOpenShell ya instalado y respeta que la salida del borrador permanezca utilizable como borrador.

### Resultado ejecutivo

**El servicio Borrador sí sirve y debe ser el preflight del ecosistema:** permite descubrir faltantes y corregirlos sin impedir producir IFC y presupuesto preliminares. La auditoría no halló evidencia suficiente para tratar ese resultado como diseño estructural aprobado ni para inferir que los servicios ya implementan una puerta completa hacia BIM constructivo autorizado y gemelo digital as-built. La brecha principal es de gobernanza del ciclo de vida y trazabilidad entre servicios; la mejora debe hacer el diagnóstico más claro y la promoción de revisiones más verificable, manteniendo la generación de borradores habilitada.

### Cambios UX aplicados

- Se aclararon las cinco tarjetas: los servicios 3 y 4 se presentan como preparación/revisión de expediente, y el servicio 5 separa demo de activos reales sujetos a revisión.
- Se agregó una nota visible que deja claro que los hallazgos no bloquean la exportación preliminar, que las omisiones quedan pendientes/reservadas y que la plataforma no concede autorización de obra.
- Los textos dinámicos ahora salen de una única definición en `frontend/bim/src/serviceWorkflow.ts`; las pruebas del módulo comprueban la clasificación de las cinco rutas y el lenguaje de revisión/autorización.
- **Límite pendiente:** este cambio aclara la interfaz; no crea un control de backend que verifique permisos ni bloquea la importación real hasta validar un expediente. Esa puerta debe implementarse junto con la persistencia de evidencias y su asociación al hash de la revisión IFC.

### P0 — coherencia del solver existente

1. Alinear `/structural/capabilities`, esquemas, README y resultados sobre P-Delta y análisis modal. Separar “implementado”, “experimental”, “no disponible” y “validado contra NSR-10”.
2. Guardar en cada corrida solver/versiones, hash del modelo, unidades, configuración, casos de carga, combinaciones y resultados de revisión. Hacer que W y E ausentes conserven estado explícito y nunca parezcan carga cero aprobada.
3. Preparar casos mínimos reproducibles para equilibrio, mecanismos, liberaciones, masa/modal, P-Delta y comparación independiente OpenSeesPy. Comparar magnitudes y signos con tolerancias explicadas.

### P1 — asegurar la entrada IFC

1. Elaborar un IDS del proyecto para `IfcProject`, unidades, emplazamiento, edificios, storeys, clasificación, material, sección, GlobalId, propiedades estructurales y estado de aprobación.
2. Evaluar IfcTester para devolver resultados trazables a GlobalId en el preflight, guardar el IDS y su versión y enviar incumplimientos a observaciones/reservados. No convertir el resultado IDS en un “cumple NSR”.
3. Probar edificios de 1, 5 y 10 pisos, IFC de distintas herramientas, unidades y modelos incompletos; medir tiempo, memoria, errores geométricos y estabilidad de resultados.

### P2 — benchmarks de diseño de concreto

1. Construir una biblioteca propia de ejemplos con cálculo manual publicado y referencia de norma, edición, cláusula y unidades.
2. Comparar únicamente los dominios coincidentes con Mento, PyNite y FoundationDesign. Guardar diferencias y explicar qué hipótesis las producen.
3. No habilitar cálculo/detallado NSR-10 por la sola presencia de un módulo con nombre NSR. La ruta debe pasar revisión de cláusula, pruebas, licencia y firma del ingeniero competente.

### P3 — elementos finitos extendidos, si hay una necesidad real

Para incluir losas, muros o cimentaciones malladas se necesita definir primero el modelo de datos, elementos, combinaciones, controles de convergencia, cargas, interfaces IFC y pruebas. En ese momento se puede hacer un spike comparativo Gmsh + XC frente a elementos que ya admita OpenSeesPy. El spike debe quedar aislado de la ruta de producción hasta cerrar rendimiento y licencias.

## Puerta de entrada para cualquier dependencia

- Registrar URL, commit/tag, licencia de cada submódulo, avisos y dependencias transitivas.
- Identificar si se instalará como paquete, se ejecutará como proceso externo o se copiará código. La licencia y la arquitectura cambian las obligaciones.
- Fijar versión, generar SBOM, revisar vulnerabilidades y conservar trazabilidad de modificaciones.
- Exigir pruebas con ejemplos verificables y revisión por un ingeniero estructural colombiano antes de usar una salida para decisión de diseño.

## Fuentes consultadas

- [PyNite, capacidades y licencia MIT](https://github.com/ICGH/PyNite/).
- [FoundationDesign, alcance publicado y licencia GPL-3](https://github.com/kunle009/FoundationDesign).
- [Gmsh, manual y condiciones de licencia/distribución](https://gmsh.info/doc/texinfo/gmsh.html).
- [concretekit, matriz publicada de códigos y estado NSR-10](https://github.com/nicolasmorenoy/concretekit).
- [Mento, normas soportadas y ejemplos de validación](https://github.com/mento-calc/mento).
- [EurocodePy, alcances y licencia en su archivo LICENSE](https://github.com/pcachim/eurocodepy).
- [XC, funciones y licencia GPL-3](https://github.com/xc-fem/xc).
- [IfcOpenShell e IfcTester](https://docs.ifcopenshell.org/ifctester.html).
- [pyNastran, formatos y licencia](https://github.com/SteveDoyle2/pyNastran).
- [OSArch](https://github.com/OSArch).
