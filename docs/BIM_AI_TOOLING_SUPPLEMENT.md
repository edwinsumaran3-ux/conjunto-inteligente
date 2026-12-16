# Suplemento al prompt maestro: herramientas BIM, cubiertas y mobiliario

Este anexo complementa el prompt maestro adjunto. Es una arquitectura de trabajo y una lista de herramientas opcionales; no instala extensiones, no activa conectores externos y no convierte una propuesta automática en diseño aprobado.

## Instrucción para el orquestador

Al recibir un proyecto:

1. Confirma la ubicación de ese proyecto, uso, unidades, alcance y archivos disponibles. No uses la ubicación de CS-05 como valor por defecto de otros proyectos.
2. Usa las extensiones del editor solo para inspección local. La validación oficial del IFC permanece en el pipeline automatizado (IfcOpenShell, esquema IFC y, cuando se defina, IDS).
3. Trata catálogos y fichas de fabricante como fuentes candidatas. Registra URL, fecha, licencia, permisos de uso comercial, unidades, formato y versión; no hagas scraping ni descargues/importes objetos sin autorización.
4. Conserva cada propuesta en una capa/variante separada, con procedencia, estado y confianza. No sobrescribas el modelo fuente y exige aprobación humana antes de incorporarla al IFC aceptado.

## Selección de cubierta o terraza

La selección debe comparar alternativas para el uso real del espacio, no aplicar una pendiente o tipología universal. Presenta, cuando sean compatibles con el programa, alternativas como cubierta inclinada a una o dos aguas, cubierta a cuatro aguas, cubierta plana técnica, terraza transitable o solución verde/fotovoltaica. La lista es para estudio, no una recomendación automática.

### Datos requeridos

- País, municipio y ubicación del lote; para el análisis local, dirección/coordenadas y requisitos urbanísticos o de licencia que correspondan.
- Uso: no transitable, mantenimiento, terraza ocupada, equipos, captación de lluvia o paneles solares; ocupación y accesos previstos.
- Plantas, huella, ejes, cortes y elevaciones; luces, apoyos y sistema estructural documentado; estudio de suelos cuando afecte el diseño.
- Exposición a lluvia y viento, cargas de uso, requisitos de incendio, drenajes existentes, puntos de descarga, parapetos y restricciones de altura.
- Sistema de cubierta y ficha técnica del fabricante: pendiente mínima/máxima, apoyos, fijaciones, traslapos, impermeabilización, aislamiento, resistencia al fuego, mantenimiento y garantía.
- Presupuesto, plazo, vida útil y preferencias de mantenimiento.

Si faltan datos determinantes, el agente debe devolver alternativas y preguntas pendientes, no completar el diseño por intuición. Una extensión de VS Code no determina cumplimiento normativo ni sustituye el cálculo estructural, la revisión de drenaje o la aprobación del profesional responsable.

### Flujo coordinado

1. **Arquitectura:** extraer del IFC/DXF la huella y niveles con IfcOpenShell; cotejar cortes/elevaciones; proponer tipologías compatibles con el uso y la forma. A2 participa cuando la cubierta o terraza incluye un programa de uso/interiorismo.
2. **Normativa (A8):** consultar fuentes oficiales vigentes de la jurisdicción, registrar norma, versión, artículos aplicables, URL y fecha. Para CS-05 se indicó Neiva, Colombia; verificar NSR-10 y sus modificaciones vigentes, POT y requisitos de licencia local antes de afirmar cumplimiento.
3. **Estructura (A4):** solicitar al profesional responsable las cargas y el diseño de correas/vigas, conexiones, anclajes y apoyos. No inferir miembros, secciones ni refuerzo desde una cubierta visual.
4. **Aguas lluvias (A6):** definir pendientes hacia desagües, sumideros/canales, bajantes, reboses y descarga; dimensionar con los datos climáticos y criterios locales verificados.
5. **Productos:** consultar BIMsmith Forge Roof u otras fichas de fabricante para comparar ensamblajes y restricciones del producto. La ficha de BIMsmith describe descargas para Revit; no asumir que entrega IFC directo ni que ofrece una API de integración. Verificar formatos de salida, términos y licencias antes de incorporar datos al catálogo propio.
6. **Comparación:** entregar matriz de alternativas con uso, geometría, pendiente y fuente, sistema/material, drenaje, estructura, cargas, cantidades, costo con fecha, mantenimiento, riesgos y decisiones pendientes.
7. **IFC:** crear cada alternativa como `IfcRoof` en una variante/capa identificada. Registrar perfil, uso, pendiente y su fuente, material, sistema, drenaje, cargas, jurisdicción, normas y estado de revisión. No convertir una opción en diseño aprobado automáticamente.
8. **Aprobación:** la arquitectura, estructura, drenaje y cumplimiento se revisan por responsables competentes. Hasta entonces, el estado debe ser `DRAFT` / `REVIEW_REQUIRED`, excluido de presupuesto constructivo y de afirmaciones de cumplimiento.

La cubierta actual de CS-05 es solo una geometría de visualización a dos aguas; su pendiente del 30 % es un supuesto, no una pendiente prescrita ni validada por la NSR-10. El material, la estructura y el drenaje siguen sin diseñarse.

## Agente A2: mobiliario desde el IFC y catálogos

El LLM propone el programa de muebles y explica la evidencia del uso del espacio; un solver determinista propone posiciones y orientaciones. El solver debe considerar la geometría real de `IfcSpace`, aperturas y recorridos, validar colisiones y reportar restricciones incumplidas. Las dimensiones de circulación y accesibilidad se parametrizan por jurisdicción y uso; no se deben presentar valores genéricos como requisito legal universal.

Orden de búsqueda:

1. Catálogo propio con licencia, dimensiones, formato, coste y fecha verificados.
2. usBIM.library, BIMobject, BIMsmith y ARCAT como fuentes candidatas; comprobar por cada objeto los términos, atribución, uso comercial, permiso de descarga, API y posibilidad de conservar sus metadatos.
3. Importación IFC o glTF/GLB con comprobaciones de unidades, origen, orientación, escala, geometría y licencia. No asumir que una cuenta gratuita permite uso comercial o integración automática.

El diseño debe proponer variantes, producir una BOM y conservar cada mueble como propuesta trazable. No insertar muebles como si estuvieran en el plano original ni inventar proveedor/precio. Para precios se exige moneda, fuente y fecha; sin verificación, marcar `SUPUESTO`.

## Extensiones de VS Code evaluadas

Son ayudas opcionales de desarrollo/revisión, no dependencias de la plataforma, servicios MCP, validadores de construcción ni sustitutos del visor BIM interno. Las instalaciones y versiones cambian; se omiten los contadores de descargas.

| Extensión | Uso recomendado en este proyecto | Límite / decisión |
|---|---|---|
| [CAD Viewer (Thingraph)](https://marketplace.visualstudio.com/items?itemName=thingraph.cad-viewer) | Revisión visual local de IFC, glTF/GLB y otros formatos 3D; útil como segundo visor. | No acredita esquema, cantidades, coordinación ni cumplimiento. No es el visor de producción. |
| [GLTF/GLB Viewer (OHZI)](https://marketplace.visualstudio.com/items?itemName=OHZIInteractiveStudio.ohzi-vscode-glb-viewer) | Inspeccionar modelos de muebles y activos glTF/GLB del catálogo. | Solo ayuda con esos formatos; no valida IFC ni sus licencias. |
| [IFC Language Tools](https://marketplace.visualstudio.com/items?itemName=wolfnepomuk.vscode-ifc) | Soporte de lenguaje y navegación de archivos STEP/IFC en el editor. | Usar como apoyo de edición; no tomar sus diagnósticos como aprobación BIM o normativa. |
| [Ifc (lilr)](https://marketplace.visualstudio.com/items?itemName=lilr.ifc-vscode) | Evaluación aislada de diagnósticos EXPRESS para IFC4X3. | El conversor actual exporta IFC4; no usar esta extensión como validador definitivo de esos IFC4 ni como único gate. |
| [IFC Viewer (Bharathi kannan)](https://marketplace.visualstudio.com/items?itemName=BharathikannanN.vscode-ifc-viewer) | Alternativa de visualización con árbol espacial y propiedades. | Su ficha indica edición en sitio con IfcOpenShell; probar solo con copias, nunca con el IFC fuente. |
| [IFC & 3D Model Viewer (Harshit Raja)](https://marketplace.visualstudio.com/items?itemName=HarshitRaja.ifc-viewer) | Alternativa ligera para revisar jerarquía IFC y OBJ/PLY. | Se solapa con CAD Viewer y el visor interno; no es necesaria en la recomendación inicial. |
| [IFCX Syntax](https://marketplace.visualstudio.com/items?itemName=yousheng.ifcx-vscode) | Ninguno para el flujo actual. | Trata IFCX/IFC5 en desarrollo; el proyecto usa IFC STEP/IFC4. |
| [Nightmesh](https://marketplace.visualstudio.com/items?itemName=MBKDevStudio.nightmesh) | Opcional si el proyecto adopta glTF/3D Tiles. | No abre IFC; se solapa con OHZI para la revisión GLB. |
| [Siccity/glTF (GitHub)](https://github.com/Siccity/glTF) | No se recomienda como extensión de VS Code todavía. | El enlace consultado apunta a un fork del repositorio de especificación glTF; confirmar el ID exacto de la extensión y su mantenimiento antes de sugerirla. |

El workspace recomienda solo CAD Viewer, OHZI GLTF/GLB Viewer e IFC Language Tools. La lista no fuerza su instalación. `IfcOpenShell`, validación de esquema IFC, pruebas del conversor y reglas IDS aprobadas siguen siendo los gates automatizados.

## Integración y aceptación

- Mantener los conectores a catálogos desactivados hasta completar revisión de términos, licencias, privacidad, API, autenticación, cuotas y atribución.
- Verificar cada extensión en una copia de un IFC/GLB de prueba; revisar permisos y editor antes de usarla con modelos de clientes.
- Para una alternativa de techo, aceptar solo el paquete de evidencias, IFC de propuesta y lista de revisiones profesionales descritos arriba.
- Para A2, ejecutar evals de inferencia del uso, colisiones, circulación, trazabilidad/licencia de objetos y precios fechados antes de activar la generación automática.
