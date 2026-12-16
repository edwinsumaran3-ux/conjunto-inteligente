# Entrenamiento del motor neuronal

Estructura esperada:

```text
data/
  images/*.png
  masks/*.png   # uint8: 0 background, 1 wall, 2 door, 3 window, 4 room
```

El pipeline es compatible con datasets de planos anotados como CubiCasa5K. Para producción se recomienda separar por proyecto/edificio para evitar fuga de estilos entre train y validation.

```bash
python -m app.floorplan3d.training.train
python -m app.floorplan3d.training.export_onnx
```

Luego define `FLOORPLAN_ENGINE=neural` y `ONNX_MODEL_PATH=/models/floorplan_unet.onnx`.

## Validación profesional obligatoria

Todo entrenamiento, exportación ONNX, inferencia, detección, corrección o
entregable derivado permanece como `DRAFT` hasta que el profesional competente
revise la versión exacta y su alcance para la jurisdicción y el proyecto.

La plataforma no aprueba automáticamente un plano porque una red neuronal,
U-Net, LLM, script o visor reporte una mayor confianza. El profesional debe
validar medidas, escala, estructura, normativas, seguridad y constructibilidad.

## Control del ciclo de modelos

- Separar datos por proyecto y tenant.
- Evitar fuga de datos entre entrenamiento, validación y prueba.
- Registrar origen, licencia, consentimiento y versión de cada dataset.
- Registrar hash, arquitectura, hiperparámetros, datos de prueba y entorno.
- Comparar contra una línea base determinista.
- Exigir métricas de aceptación y análisis de errores antes de promoción.
- Mantener modelo anterior disponible para reversión.
- Auditar entrada, salida, versión del modelo y responsable de aprobación.
- No usar DWG/DXF/IFC privados para entrenamiento compartido sin autorización
  expresa y derechos verificables.
