# Integración BIM estructural: referencias y alcance implementado

## Referencias revisadas

Revisión de los repositorios públicos consultados el 13 de diciembre de 2026. Las descripciones siguientes se basan en sus README, manifiestos y licencias; no se descargó ni incorporó código de esos proyectos.

| Proyecto | Capacidades declaradas y comprobadas | Licencia declarada | Límite relevante |
|---|---|---|---|
| [HyperFrame](https://github.com/candidoalfilho/hyperframe/tree/1b6498cb5b65be90ca48b35f5018c58fdc9e11e6) | Aplicación TypeScript para modelado y análisis estructural; su README describe análisis, dimensionamiento y dibujos bajo normas ABNT. | MIT | El propio README la presenta como software en desarrollo y dice que los resultados no sustituyen al ingeniero. Su política de validación deja pendiente comparación independiente con herramientas de referencia. No se adoptan sus resultados ni sus coeficientes para Colombia o Perú. |
| [etacad](https://github.com/AxelTAG/etacad/tree/1da7d75a9c659c4edb1ba06d2be72554a356d465) | Biblioteca Python basada en ezdxf para crear dibujos de vigas, columnas, losas y elementos de barras a partir de dimensiones y armaduras entregadas por el usuario. | MIT | Es principalmente dibujo y documentación; las entradas de diseño deben proceder de una fuente aprobada. |
| [rebardxf](https://github.com/jmurgass99/rebardxf/tree/570aa83a28ac2036ad2669681347d1e5b781fdb2) | Biblioteca Python/ezdxf para detalles y cuadros de barras, longitudes y exportación DXF. | MIT | Su README declara explícitamente que no dimensiona el acero ni genera un BIM completo. Documenta convenciones ACI 318 y BS 8666; no se presumen aplicables a NSR o RNE. |

Las tres licencias permiten reutilización bajo sus términos, incluida la conservación de avisos de copyright y licencia cuando se redistribuya código. Esta integración es una implementación independiente inspirada en capacidades generales; no copia ni incorpora código de los repositorios.

## Integración entregada

Se añadió una auditoría de preparación estructural para archivos IFC ya registrados en el gemelo:

- Cuenta vigas/miembros, columnas, losas, cimentaciones, muros, armaduras, ejes y niveles IFC.
- Detecta muros que declaran `LoadBearing` y no infiere esa propiedad por su forma.
- Resume cobertura de conjuntos de cantidades y asignaciones de materiales.
- Devuelve observaciones y siguientes pasos explícitos, con estado `PRELIMINARY_REVIEW_REQUIRED`.
- Está disponible en el panel **Flujo → Revisión estructural del IFC**, para un modelo guardado y una sesión autenticada.

Ruta API: `GET /api/v1/digital-twin/model-versions/{model_version_id}/structural-readiness`.

La auditoría se limita a presencia y metadatos IFC. No calcula cargas, esfuerzos, estabilidad, secciones, armaduras ni conformidad normativa; tampoco genera un plano estructural ni coloca sensores. No modifica la conversión DXF→IFC, los modelos guardados ni el motor presupuestario.

## Próximos incrementos recomendados

1. Importar y coordinar ejes, niveles y geometría estructural desde planos separados, conservando el IFC arquitectónico original y su trazabilidad.
2. Vincular secciones y materiales de elementos estructurales únicamente desde documentación aportada o aprobada por el profesional responsable.
3. Implementar un contrato versionado para un motor de análisis separado, con jurisdicción/edición normativa obligatorias, unidades, combinaciones y pruebas contra referencias independientes antes de habilitar resultados de diseño.
4. Generar dibujos DXF y planillas solo a partir de datos de diseño aprobados; registrar versión, unidades, capas, procedencia y estado de revisión.
5. Asociar sensores del gemelo digital a elementos y ubicaciones verificados en sitio, diferenciando explícitamente posiciones propuestas de dispositivos instalados.

## Pruebas

`backend/app/modules/digital_twin/tests/test_structural_readiness.py` cubre modelos arquitectónicos sin clasificación estructural, inventario con elementos estructurales y metadatos, y rechazo de IFC inválido. El endpoint respeta el tenant autenticado, limita archivos a 20 MB y no escribe cambios en el modelo.
