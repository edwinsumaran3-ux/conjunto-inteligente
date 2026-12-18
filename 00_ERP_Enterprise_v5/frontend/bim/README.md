# Visor BIM: demo de conjunto residencial

## Servicios BIM independientes

La pantalla de inicio separa cinco productos:

1. **Construir desde cero — borrador**: genera DXF e IFC demostrativos, costos y gemelo comercial.
2. **Convertir DXF existente — borrador**: procesa DXF y produce IFC demostrativo con advertencias.
3. **DXF profesional desde cero — definitivo**: solo continúa con expediente completo después de aceptar la propuesta.
4. **IFC profesional definitivo**: exige DXF, memorias, planos de disciplinas, firma y sello.
5. **Gemelo digital**: ofrece DEMO comercial o modelo real vinculado a activos autorizados.

Los documentos borradores llevan `DRAFT`, `NO CONSTRUIR` y presupuesto preliminar. No requieren acreditación profesional para pruebas comerciales.

Para entregas definitivas se pueden adjuntar planos arquitectónicos, estructurales, eléctricos, sanitarios, gas, seguridad contra incendios, geotecnia, memorias, firma y TSA. El responsable, matrícula, vigencia y aceptación quedan trazados.

## Iniciar la importación

**Construir plano desde cero** permite generar un DXF editable con capas
semánticas y plantas identificadas. Antes de generarlo, se ingresa la
elevación en metros de cada piso respecto al datum del proyecto; no se asigna
una separación genérica. **Convertir este DXF a IFC** reusa el preanálisis y
la conversión IFC4 del flujo CAD, aplicando esas elevaciones a las plantas IFC.
El modelo sigue siendo un borrador y necesita revisión y aprobación profesional
antes de uso oficial o construcción.

Al abrir `/bim/`, la primera pantalla solicita un archivo **DWG/DXF**. Con una sesión API válida, el DWG se convierte a DXF, el DXF se transforma en un borrador IFC4 con geometría 3D y el modelo se abre automáticamente en el visor. Los tipos semánticos y alturas se infieren desde capas, unidades y texto de niveles; el resultado queda registrado como DRAFT y requiere revisión humana. El DXF convertido se descarga y el análisis local opcional puede reintentarse sin impedir la visualización IFC.

El modo BIM Pro agrega Psets, cantidades, clasificación, sensores candidatos, inspector, medición, corte por caja, mini-mapa y recorrido en primera persona. El visor se abre mediante un recurso autenticado y conserva el visor IFC estándar como flujo alternativo.

Los perfiles de instrucciones de `.github/agents/` siguen disponibles para Copilot Chat. La carga automática usa, por separado, el servicio local aislado `cad-agent` con Ollama; no depende de que el usuario seleccione un agente en Copilot Chat.

Si ya existe un IFC, **Cargar IFC** lo abre en el visor y, con una sesión válida, lo importa al gemelo. El selector superior conserva el IFC de ejemplo, los modelos importados y **Conjunto residencial completo · DEMO**, disponible también desde la pantalla inicial. Los controles de vista permiten enfocar cada torre, los tres sótanos, las amenidades, los jardines y el puesto de vigilancia.

La escena paramétrica ilustra:

- Tres edificios, 14 pisos residenciales por edificio y cuatro departamentos representados por piso.
- Elementos arquitectónicos y constructivos representativos: pórticos con columnas y vigas, losas, fachadas acristaladas con parasoles, divisiones interiores, vestíbulos, accesos, escaleras con peldaños y descansos, puertas de ascensor, balcones y equipos por piso. Son geometría de presentación, no detalles estructurales listos para construir.
- Fachadas laterales y frontales con mayor área acristalada, jardineras de balcón y follaje instanciado; materiales PBR, iluminación de entorno y luz direccional. Los mapas de sombras no se activan porque el WebGL del visor de prueba rechaza sus shaders.
- Tres niveles subterráneos con 100 plazas de estacionamiento representadas por nivel.
- Instalaciones esquemáticas de ventilación, montantes eléctricos y sanitarios, equipos HVAC, tanques elevados y cisternas.
- Una categoría seleccionable de cuartos técnicos e infraestructura: subestación, transformadores, celdas de media tensión, tableros, distribución y postes/líneas eléctricas; generadores, ATS, UPS y combustible de respaldo; almacenamiento, regulación, válvulas, detección y montantes de gas; pozos, bombeo, filtración, presurización, sumideros y ventilación de sótanos; maquinaria de ascensores, distribución por piso, detección/alarma de incendio, rociadores, gabinetes y ocho hidrantes exteriores.
- Estrategias sostenibles representadas visualmente: paneles fotovoltaicos, cubiertas verdes, protecciones solares, luz y ventilación natural, captación pluvial y reutilización de agua, superficies ajardinadas y pavimentos peatonales. No se calculan consumos, emisiones ni puntuaciones LEED/BREEAM/EDGE.
- Piscina, cancha de césped sintético, tenis, gimnasio, salón de eventos, área infantil, parque, pileta ornamental y senderos.
- Automóviles y camionetas animados sobre una ruta cerrada que permanece dentro de los tramos pavimentados de la vía perimetral.
- Peatones y automóviles/camionetas animados localmente para una presentación interactiva.
- Un panel de puesto de vigilancia con cuatro previsualizaciones gráficas de ejemplo, dos operadores ficticios y una bitácora virtual.

## Alcance y honestidad de la demo

Esta geometría se genera en el navegador; **no es un IFC de diseño, un levantamiento conforme a obra ni un BIM validado**. Los vehículos, peatones, cámaras, personal, indicadores, sensores y eventos son simulados. Los sistemas eléctricos, de gas, incendio, bombeo, ventilación y maquinaria son componentes representativos sin dimensionamiento, conexiones coordinadas, cálculo, selección de equipos, certificación ni validación normativa; no son instrucciones de construcción ni sustituyen ingeniería profesional. Las previsualizaciones son ilustraciones generadas con CSS: no muestran video y no implican cámaras conectadas, identificación de personas ni vigilancia real. El movimiento en pantalla es una animación local, no una conexión IoT en tiempo real. Si el navegador bloquea WebGL, el demo y su modelo paramétrico se renderizan en 3D SVG; la vista IFC requiere WebGL.

Los valores de ocupación y monitoreo están identificados como DEMO y no deben comunicarse como operación real. Para convertir el concepto en un gemelo verificable se debe importar un IFC autorizado del proyecto, vincular activos y dispositivos físicos, acordar sus atributos y unidades, y conectar fuentes de telemetría y video con sus controles de acceso, privacidad y auditoría.

La opción **IFC de ejemplo · torre_demo.ifc** conserva el visor IFC existente; los modelos IFC cargados/importados siguen disponibles por separado.

El borrador BIM Pro de CS-05 se publica como demo estática en `public/cs05-bim-pro/`: el enlace de la pantalla inicial abre `viewer.html`, y también están disponibles `model.ifc`, `report.json` y el paquete ZIP. La conversión está marcada `NEEDS_REVIEW`; incluye ventanas inferidas, sistemas MEP conceptuales y cantidades geométricas preliminares. No representa telemetría ni sistemas conectados, no es un presupuesto aprobado y no se importa automáticamente a un tenant.

La conversión DWG→DXF con LibreDWG 0.14 es experimental y requiere el worker aislado, token interno y revisión legal GPL aprobada. Después, el API autenticado reenvía el DXF al agente local; el API pasa el tenant del JWT y el servicio exige su token interno. Consulta [`../../docs/BIM_IMPORT_PIPELINE.md`](../../docs/BIM_IMPORT_PIPELINE.md) para el despliegue y las limitaciones. El perfil Compose de agentes es opcional: descarga el modelo local `llama3.2:3b` la primera vez y necesita memoria suficiente; no habilites el perfil en equipos que no puedan alojar el modelo.

El workspace incorpora perfiles de coordinación y revisión en [`.github/agents/`](../../../.github/agents/) y el skill CAD→BIM en [`.github/skills/cad-to-bim-delivery/`](../../../.github/skills/cad-to-bim-delivery/). Estos perfiles preparan análisis y borradores trazables; no convierten CAD ni certifican diseños. La memoria aprobada del proyecto tampoco equivale a entrenar redes neuronales.

## Referencias consultadas

Se revisaron proyectos públicos como [Three.js-City](https://github.com/mauriciopoppe/Three.js-City) para el enfoque de vías y vehículos, [ThatOpen/engine_components](https://github.com/ThatOpen/engine_components) como referencia de herramientas BIM sobre Three.js, [recast-navigation-js](https://github.com/isaac-mason/recast-navigation-js) para navegación de multitudes y proyectos chinos como [ECIOTHREE](https://github.com/Jacco-su/eciothree) y [Mars3D](https://github.com/marsgis/mars3d) para visualización IoT/GIS y operación de smart parks. Se aplicaron ideas de organización visual y simulación, no se copiaron ni incorporaron archivos de esos repositorios. Mars3D conserva condiciones de marca para su edición comunitaria, por lo que no se incorpora al producto. Para sostenibilidad, se tomaron como guía conceptual la captación y reutilización de agua, la generación solar, la protección solar y las cubiertas vegetadas descritas por [Editeca](https://editeca.com/construccion-sostenible/).

La receta recibida proponía el `WebGLPathTracer` de `three-gpu-pathtracer`; el repositorio oficial actual lo marca como obsoleto y dirige a una implementación WebGPU distinta. Por eso no se añadió el paquete ni se presenta una captura ordinaria como path tracing. La escena tampoco simula certificación ambiental, cargas estructurales, BIM coordinado ni colisiones de peatones.

## Validación

Desde `00_ERP_Enterprise_v5/frontend`:

```powershell
npm test -- bim/src/communityDemo.test.ts
npm run typecheck
npm run build:bim
```
