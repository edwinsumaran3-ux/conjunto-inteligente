# Informes de proyecto y avance

El panel **Informes de proyecto** genera una instantánea actual del tenant o de un
modelo BIM elegido. Se consulta al actualizar y al solicitar cada descarga; no se
guarda una copia antigua ni se mantiene un proceso permanente en segundo plano.
La descarga HTML es una presentación autónoma de 25 láminas con carrusel horizontal
o vertical, selección de lámina, navegación con teclado, modo presentador, gráficos
SVG, narración mediante voz del navegador, compartir por WhatsApp y una opción de
impresión/guardar como PDF. Incluye los datos JSON y el libro Excel incrustado para
abrirse sin cargar recursos de terceros.

## Descargas y API

- `GET /api/v1/reports/construction`: datos estructurados del informe.
- `GET /api/v1/reports/construction/download.html`: presentación interactiva.
- `GET /api/v1/reports/construction/download-details.html`: informe tabular de datos
  fuente y cobertura.
- `GET /api/v1/reports/construction/download.xlsx`: libro Excel con hojas de resumen,
  presupuesto, APU, mano de obra, maquinaria, suministros, cronograma, flujo de caja,
  curva S, supuestos, fuentes de precios, etapas/costos, modelos BIM, tipos IFC,
  materiales, inventario, finanzas, pagos, operación y cobertura. Las plantillas
  incorporan fórmulas, validación de datos y gráficos; los campos sin fuente quedan
  en blanco para no aparentar importes aprobados.
- Todos los endpoints requieren autenticación. `model_version_id` limita el corte al
  modelo solicitado, validado dentro del tenant autenticado.

## Datos consolidados

El agente determinístico lee versiones BIM, registros IFC, validaciones IDS,
selecciones de material guardadas en la plataforma y sus observaciones de precio más recientes; también
resume catálogo e inventario, documentos y pagos contables, y órdenes operativas.
El total de registros IFC incluye elementos, geometría, relaciones y propiedades; no
equivale al número de componentes físicos. Las categorías de sistemas cuentan solo
clases IFC reconocidas y no clasifican proxies sin una propiedad explícita. Los
importes conservan moneda y estado; los saldos de diferentes monedas no se suman.

## Límites deliberados

El esquema actual no mantiene una programación de obra ni un vínculo de presupuesto,
gasto, factura, pago o existencia con un modelo BIM y etapa de construcción. Por eso:

- los informes no inventan etapas, fechas, porcentajes de avance o cumplimiento;
- los saldos contables se etiquetan como tenant y no como costo del proyecto;
- las cantidades de inventario se muestran por unidad, sin valor monetario si no hay
  costo unitario;
- una cotización de material no se trata como compra ni se multiplica por cantidades
  IFC si no hay metrado compatible.

Estas brechas aparecen en el panel y en la hoja `Cobertura y brechas`. Para obtener
costo real por etapa se necesita primero registrar etapas, presupuesto, metrados y
asociaciones auditables de compras/gastos al proyecto.

La presentación usa `[POR CONFIRMAR]` para datos de cliente, marca, áreas, presupuesto,
plazo, contacto, vigencia y demás datos que no existen en la plataforma. Los escenarios
no calculan montos mientras no haya un presupuesto base verificable. La opción de PDF
abre el diálogo de impresión del navegador para guardar como PDF; no es una conversión
PDF en servidor. WhatsApp abre el selector de destinatario si no existe un número de
empresa. El enlace del visor queda pendiente hasta configurar una URL pública segura
en los metadatos del modelo.
