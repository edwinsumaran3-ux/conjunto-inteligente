# Inventario de repositorios de ingeniería estructural

Auditoría de código fuente y arquitectura, realizada el 13-12-2026. Se fijan los commits consultados para que las referencias sean reproducibles. Esta revisión no ejecutó los paquetes upstream ni reutilizó código.

## HyperFrame

- Repositorio y commit: [candidoalfilho/hyperframe](https://github.com/candidoalfilho/hyperframe/tree/1b6498cb5b65be90ca48b35f5018c58fdc9e11e6).
- Lenguaje/estructura: TypeScript, monorepo; el paquete `packages/engine` separa `model`, `geometry`, `analysis`, `nbr`, `design`, `drawing`, `dxf`, `geotech`, `io` y `report`. El motor declara cero dependencias runtime; usa TypeScript y Vitest para desarrollo/pruebas.
- Código revisado: `analysis/frame3d.ts` define pórtico espacial de 12 GDL y matrices de rigidez Euler–Bernoulli; `analysis/solve.ts` numera GDL, aplica diafragmas, monta y resuelve rigidez skyline; `analysis/modal.ts` calcula modos por flexibilidad condensada y Jacobi; `analysis/pdelta.ts` implementa iteración P-Delta. `nbr/nbr6118` contiene materiales, vigas, columnas, losas, punzonamiento, cimentaciones y otras verificaciones; `nbr6123`, `nbr8681`, `nbr15421` cubren viento, combinaciones y sismo brasileños. `design` y `drawing` contienen dimensionamiento, armaduras, planchas y reportes; `dxf` implementa entrada/salida de dibujos.
- Aplicabilidad: referencia técnica para contratos de geometría, ensamblaje/solución, anclajes analíticos y pruebas; no es un motor aprobado para Colombia o Perú. Sus coeficientes/criterios NBR no se trasladan a NSR ni RNE.
- Pruebas/limitaciones: existen pruebas Vitest en `packages/engine/test` para solver, combinaciones, modal, P-Delta, NBR, geometría, detalles y DXF. `VALIDATION.md` reconoce que falta comparación independiente con herramientas estructurales de referencia. El README advierte que el software está en desarrollo y no sustituye al ingeniero. README y `VALIDATION.md` reportan versiones/conteos distintos (badge 1062 frente a política que aún describe v0.2.3/266); no se trataron esos conteos como resultados de esta auditoría.

## etacad

- Repositorio y commit: [AxelTAG/etacad](https://github.com/AxelTAG/etacad/tree/1da7d75a9c659c4edb1ba06d2be72554a356d465).
- Lenguaje/estructura: Python; `beam.py`, `column.py`, `slab.py`, `bar.py`, `stirrup.py`, `spaced_bars.py`, `concrete.py`, `cadtable.py` y `geometry/`. `Beam`, `Column`, `Slab`, `Bar`, `Stirrup` y `SpacedBars` aceptan medidas/armaduras y ofrecen rutinas de dibujo longitudinal, transversal, detalles y tablas DXF.
- Dependencias: `attrs` y `ezdxf`, declaradas en `setup.py`/`requirements.txt`; la plataforma ya declara `ezdxf`.
- Pruebas/limitaciones: el directorio `tests/` contiene pruebas Python y archivos DXF esperados para barras, vigas, columnas, losas, concreto y tablas. El README indica que las cimentaciones aisladas, pilotes y caissons estaban como funciones futuras; `etacad/isolated_footing.py` está vacío salvo el archivo mínimo. Es una biblioteca de dibujo paramétrico, no un solver estructural ni una herramienta IFC.

## rebardxf

- Repositorio y commit: [jmurgass99/rebardxf](https://github.com/jmurgass99/rebardxf/tree/570aa83a28ac2036ad2669681347d1e5b781fdb2).
- Lenguaje/estructura: Python; núcleo DXF/capas (`core.py`), secciones de vigas/columnas, detalles de armadura, planta de cimentación, formas y longitudes de corte, cuantificación, planillas, plantillas, estados de revisión y adaptadores opcionales.
- Código revisado: `BeamDetail` y `ColumnRebarDetail` dibujan geometría y cuadros a partir de parámetros recibidos; `layout_rebar_direction` distribuye barras y comprueba límites de espaciamiento, pero recibe el As que debe proporcionar el calculista; `rebar_cut_length.py` calcula longitud geométrica según fibra neutra/dobleces; `rebar_quantities.py` agrupa peso a partir de marcas, longitudes y cantidades aportadas.
- Dependencias: Python >=3.11 y `ezdxf>=1.0`; extras opcionales `api`, `autocad` y `test` (incluye pytest/Hypothesis). La plataforma ya incluye ezdxf y FastAPI.
- Pruebas/limitaciones: hay pruebas unitarias, de invariantes/propiedades, DXF esperado, API y puente FastSAP; pruebas AutoCAD requieren entorno externo. README y `docs/LIMITACIONES.md` dicen explícitamente que no calcula As, anclajes ni solapes, no produce un BIM completo y requiere revisión. El documento de limitaciones registra casos simplificados en representación de barras/capas y recomienda verificar DIMENSION/HATCH en DXF.

## Recomendación de aprovechamiento

1. Reutilizar primero conceptos y contratos, no copiar motores sin evaluación.
2. Evaluar HyperFrame como referencia o adaptador aislado solo después de definir jurisdicción, entradas, validación independiente y límites profesionales.
3. Considerar etacad/rebardxf únicamente para dibujo de datos de diseño ya aprobados; su uso exigiría adaptar nomenclaturas, unidades, capas, revisiones y validaciones.
4. No usar ninguna de estas bibliotecas para inferir un sistema estructural desde un plano arquitectónico.

Los detalles de licencia están en [MATRIZ_LICENCIAS.md](./MATRIZ_LICENCIAS.md); el plan y las brechas en [PLAN_IMPLEMENTACION.md](./PLAN_IMPLEMENTACION.md).
