# Catálogo de materiales de construcción (fase inicial)

La API incorpora un maestro de materiales por tenant para Colombia (`CO`) y Perú
(`PE`), observaciones de precio con fuente, fecha, región, moneda y tratamiento
tributario, y selección persistente por GUID de elemento IFC. Las monedas del
alcance inicial son COP para Colombia y PEN para Perú. Cada selección debe
contener un material o declarar explícitamente `not_applicable=true`.

Endpoints autenticados bajo `/api/v1`:

- `POST /construction/materials`: crea un material propio del tenant.
- `GET /construction/materials?country_code=CO`: busca materiales y devuelve
  la observación más reciente para esa región exacta. Si no hay observación,
  la API devuelve `NO_OBSERVATION`; nunca genera un precio estimado.
- `POST /construction/materials/{id}/price-observations`: registra una
  observación fechada, de índice público, cotización de proveedor o carga
  manual, con URL/referencia y tratamiento fiscal.
- `POST /construction/materials/import`: previsualiza (`dry_run=true`) o
  importa cotizaciones CSV/XLSX validadas, con máximo 10 MiB y 5.000 filas.
  La importación se rechaza completa si hay alguna fila inválida; el hash del
  archivo evita volver a importar el mismo archivo al mismo tenant.
- `POST /construction/cost-indices/import` y `GET /construction/cost-indices`:
  registran y consultan índices de costos en una tabla distinta de precios por
  unidad. Un índice no se convierte ni se usa como precio de material.
- `GET /construction/price-sources`: informa las fuentes consultadas y el
  estado de verificación del feed; no afirma que exista una API automatizable.
- `PUT /construction/models/{model_version_id}/elements/{global_id}/material-selection`:
  guarda o reemplaza la selección de ese elemento IFC.
- `GET /construction/models/{model_version_id}/material-selections`: consulta
  las selecciones registradas.
- `GET /construction/materials/{material_id}/price-observations/{id}/tax-estimate`:
  evita doble impuesto si la fuente lo incluye; solo calcula impuesto excluido
  cuando existe un código y una regla tenant/empresa efectiva en la fecha de la
  cotización. Sin regla o tratamiento conocido no devuelve un total inventado.

## Formatos de importación

CSV UTF-8 o XLSX con encabezados en minúsculas (también se aceptan separadores
CSV coma, punto y coma o tabulador). Cotizaciones: columnas requeridas
`material_code,country_code,currency,unit_price,source_type,source_name,observed_on,tax_treatment`;
opcionales `region_code,source_url,source_reference,valid_until,tax_code,notes`.
Los códigos deben existir como materiales activos del tenant y país. Las fechas
se expresan `YYYY-MM-DD`; cada precio conserva moneda, unidad del material,
región y procedencia.

Índices: columnas requeridas
`country_code,source_name,series_code,series_name,reference_period,index_value`;
opcionales `source_url,region_code,base_period,published_on`. `reference_period`
debe ser el primer día del mes. Importar un archivo primero valida y muestra
errores por fila; solo la confirmación escribe todas las filas válidas.

`WITHIN_VALIDITY` solo significa que la fecha `valid_until` no ha vencido;
no garantiza disponibilidad ni que el precio sea minorista o actual en mercado.
`VALIDITY_UNKNOWN` indica que la fuente no entregó fecha de vencimiento.
`observed_on` y la procedencia deben acompañar todo cálculo posterior.

La interfaz BIM ofrece selección persistente por elemento, opción explícita
«No aplica», alta de materiales, prevalidación/importación de cotizaciones e
índices y cálculo fiscal a partir de reglas configuradas.

## Alcance de las fuentes públicas

- DANE publica el ICOCED, un índice de costos de construcción, no una lista de
  precios minoristas por material/unidad. La página oficial identificada es
  [ICOCED](https://www.dane.gov.co/index.php/estadisticas-por-tema/precios-y-costos/indice-de-costos-de-la-construccion-de-edificaciones-icoced).
  La página y su esquema/descarga/licencia no pudieron verificarse directamente
  desde el entorno de desarrollo; por eso el feed automático está desactivado.
- La [colección INEI Informes de precios e IPC](https://www.gob.pe/institucion/inei/colecciones/6033-informes-de-precios)
  se pudo consultar y publica informes de IPC general; no se verificó que esa
  colección sea la serie de precios unitarios de materiales de construcción.
  La antigua URL encontrada para el índice unificado de construcción responde
  “No existe la URL solicitada”.

Los archivos de índices descargados/importados deben conservar nombre de serie,
periodo base, región, fecha de publicación y URL de origen. Mientras la fuente
no exponga un feed verificable con formato y términos de uso claros, no se hace
scraping, no se anuncian precios “en tiempo real” y no se transforma el índice
en una cotización.

Este núcleo no incluye un catálogo nacional precargado, integración directa de
fuentes oficiales, ni cobertura legal/tributaria normativa completa para cada
departamento. El motor fiscal existente solo calcula con reglas versionadas que
cada tenant haya configurado.
