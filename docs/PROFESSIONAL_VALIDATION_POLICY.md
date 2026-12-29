# Regla obligatoria de validación profesional

## Regla final

Todo resultado, análisis, plano, modelo, cálculo, presupuesto, corrección,
modificación, exportación, optimización, recomendación constructiva o
entregable producido por personas, agentes, inteligencia artificial,
herramientas neuronales, scripts o servicios de Conjunto Inteligente debe ser
revisado y validado por el profesional competente antes de utilizarse como
documento aprobado, para permisos, contratación, compra, construcción,
intervención, operación física o mantenimiento.

Esta regla no impide crear, explorar, corregir, iterar, exportar o imprimir
borradores dentro de la plataforma. La validación profesional es una etapa
final anterior al uso oficial o a la ejecución, no una autorización previa para
diseñar. Los límites de seguridad, tamaño, formato, acceso y privacidad siguen
aplicando.

En las rutas de Borrador, la interfaz debe mostrar como orientación qué datos
del profesional y qué evidencias se requerirán para una revisión posterior.
Mostrar esa guía no exige que el usuario ya tenga profesional asignado y no
puede bloquear la creación o exportación de IFC y presupuesto preliminares. La
guía tampoco registra una validación, identifica por sí sola a un responsable,
ni convierte el resultado en documento autorizado.

Esta regla aplica sin excepción a vivienda, edificios, conjuntos residenciales,
conjuntos de casas, conjuntos de edificios, oficinas, fábricas, almacenes,
naves industriales, hoteles, comercios, infraestructura, correcciones,
ampliaciones, reparaciones y proyectos futuros.

## Estados obligatorios

| Estado | Significado |
|---|---|
| `DRAFT` | Resultado generado o editado; no constituye aprobación profesional. |
| `PENDING_PROFESSIONAL_VALIDATION` | Resultado completo o parcial pendiente de revisión. |
| `UNDER_PROFESSIONAL_REVIEW` | Profesional identificado y revisión en curso. |
| `VALIDATED` | El profesional registró revisión expresa dentro de un alcance definido. |
| `VALIDATED_WITH_CONDITIONS` | Revisión expresa válida solo con las condiciones documentadas. |
| `REJECTED` | El profesional rechazó el resultado o exige corrección. |
| `SUPERSEDED` | Existe una versión posterior y el registro anterior ya no controla. |

Ningún formato DXF, IFC, HTML, PDF, Excel, informe, captura, simulación,
predicción neuronal o cálculo puede elevar automáticamente el estado a
`VALIDATED`.

## Alcance mínimo del registro profesional

Antes de registrar una validación deben existir al menos:

- tenant y proyecto/caso;
- profesional responsable;
- matrícula, licencia o identificación profesional aplicable;
- disciplina y jurisdicción;
- versión exacta del archivo o resultado;
- hash del contenido cuando esté disponible;
- alcance revisado;
- criterios y normativa utilizados;
- decisiones o correcciones exigidas;
- fecha de revisión;
- vigencia o fecha de próxima revisión;
- estado final: aprobado, aprobado con condiciones o rechazado;
- firma o autorización verificable conforme al proceso legal aplicable.

Si falta un campo esencial, el resultado permanece
`PENDING_PROFESSIONAL_VALIDATION`.

## Responsabilidades

- **La plataforma** puede analizar, inferir, proponer, calcular de forma
  preliminar, exportar y registrar evidencia.
- **El profesional responsable** verifica geometría, medidas, unidades,
  cargas, estabilidad, cimentación, materiales, sistemas, normativa,
  constructibilidad, seguridad, permisos y ámbito legal.
- **El operador** no presenta el resultado como aprobado salvo que exista el
  registro profesional correspondiente.
- **La persona propietaria o administradora** conserva y entrega la versión
  validada y sus condiciones.

## Alcance tecnológico

La regla se aplica a:

- generación desde datos generales;
- conversión DWG/DXF/IFC;
- edición de planos;
- corrección geométrica o de etiquetas;
- detección neuronal;
- generación con modelos LLM;
- cálculos de presupuesto, metrados y cantidades;
- entrenamiento o actualización de modelos;
- recomendaciones operativas o estructurales;
- informes, cronogramas, memorias y anexos;
- exportaciones PDF/DXF/IFC/Excel/HTML;
- gemelo digital y visualizaciones.

Los resultados generados por IA no sustituyen cálculos firmados, licencias,
permisos ni responsabilidades profesionales.

## Entrenamiento neuronal

La inferencia de un modelo ya entrenado no constituye aprendizaje continuo. La
plataforma no debe entrenar automáticamente modelos compartidos con cada plano
que se carga o genera. El aprendizaje con datos de clientes requiere
autorización explícita, derechos de uso comprobados, aislamiento por tenant,
curación/versionado del dataset y evaluación antes de promover un nuevo modelo.
