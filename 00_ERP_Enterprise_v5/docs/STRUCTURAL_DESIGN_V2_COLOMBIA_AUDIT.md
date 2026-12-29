# Auditoría de integración estructural para Colombia

**Alcance:** integración de la utilidad de interacción biaxial de columnas
recibida en `archivos-para-copiar.zip` y revisión de las instrucciones de
`LEEME-auditoria.md`. Esta nota no certifica un diseño ni sustituye una
interpretación jurídica o estructural del proyecto.

## Decisión sobre los adjuntos

- Se incorporaron el adaptador `engine/column_interaction.py`, el motor fuente
  y su licencia MIT/procedencia, y la prueba suministrada.
- El motor se conserva aislado. No participa en `build_report`, en endpoints ni
  en decisiones de aprobación. La utilidad declara `status: DRAFT` y
  `professional_validation_required: true`.
- El valor `ok` describe únicamente el resultado de la superficie de
  interacción implementada y el intervalo de cuantía que comprueba. No debe
  mostrarse como “cumple NSR-10”, aprobación del diseño o permiso de obra.
- No se copiaron las demás piezas excluidas por la auditoría adjunta. El motor
  general del módulo ya declara expresamente limitaciones de sismo, viento,
  esbeltez, P-Delta, flexocompresión y geotecnia.

## Contraste normativo

La referencia reglamentaria colombiana es la NSR-10 adoptada mediante el
Decreto 926 de 2010, junto con las modificaciones y correcciones aplicables,
entre ellas los Decretos 1401 y 1580 de 2023. La NSR-10 y su texto vigente deben
determinarse para cada proyecto, incluida cualquier regla de transición que
resulte aplicable a su licencia.

El código importado declara explícitamente `ACI 318-25`. No se acreditó que
ese código reproduzca las disposiciones de concreto reforzado de la NSR-10
(basada en una edición anterior de ACI) ni sus requisitos sísmicos. Mantener la
función desacoplada evita presentar esta diferencia como una verificación
colombiana. La verificación futura requiere cotejo artículo por artículo con
el texto oficial aplicable, casos de referencia independientes y revisión de
un profesional competente.

La Ley 400 de 1997 asigna a los profesionales bajo cuya dirección se elaboran
los diseños la responsabilidad de estos y exige que los diseños se suscriban
por profesionales matriculados y facultados. La Ley 1796 de 2016 regula,
entre otros asuntos, revisión estructural independiente y supervisión técnica
para los casos y umbrales allí previstos, con condiciones que deben evaluarse
para el proyecto. La validación digital del ERP registra evidencia del flujo;
no acredita por sí sola matrícula, idoneidad, firma profesional válida,
independencia del revisor, licencia urbanística ni autorización para construir.

## Proceso que debe seguir la integración

1. Registrar ubicación, uso, geometría, suelos, materiales, sistema estructural
   y datos suficientes para determinar la norma, amenaza y grupo de uso.
2. El profesional responsable determina las disposiciones NSR-10 y demás
   reglas aplicables, combinaciones y demandas de diseño.
3. Tratar toda salida automática como borrador y conservar versión de motor,
   datos de entrada, unidades, hipótesis, advertencias y huella de artefactos.
4. Someter planos, memorias y estudios a firma y revisión profesional; evaluar
   de manera específica si corresponde revisor independiente y supervisión
   técnica según ley, reglamento, licencia y características del proyecto.
5. Mantener `construction_authorized: false` hasta completar los procesos
   formales externos al motor. El endpoint actual de validación profesional
   no autentica una firma ni concede autorización de construcción.

## Verificación de esta integración

Se añadió la prueba recibida a la suite del módulo. Ejecutar desde
`00_ERP_Enterprise_v5/`:

```powershell
python -m pytest -q backend/app/modules/structural_design_v2/tests
```

## Hallazgos adicionales y cambios aplicados

- **Diseno v2:** el perfil real mezcla ACI 318-19 para elementos con ASCE 7-22
  para combinaciones, pero `code` aceptaba etiquetas arbitrarias. Se fijo la
  etiqueta en servidor y cliente; ahora no se puede etiquetar como NSR-10.
  Respuestas y memorias indican `nsr10_compliant: false` y
  `normative_status: NOT_ESTABLISHED`.
- **Acciones laterales en diseno v2:** el generador tenia terminos W/E pero no
  recibe demandas W/E ni calcula viento/sismo. Cada reporte ahora deja explicito
  que esas contribuciones no estan modeladas y no sirven para verificar NSR-10.
- **Solver de porticos:** las combinaciones NSR-10 se forman con roles que el
  solicitante entrega, pero faltaban advertencias sobre roles ausentes. La
  respuesta ahora informa roles presentes/ausentes, exige un caso D y deja la
  cobertura sujeta a confirmacion profesional.
- **Reduccion de carga viva:** se podia activar B.2.4.2.2 sin capturar uso ni
  L0 para aplicar sus excepciones. La API ahora rechaza esa opcion hasta que
  esos datos y reglas se incorporen. El generador interno conserva la opcion
  para codigo que ya haya verificado elegibilidad.
- **Diseno preliminar de acero, concreto y zapatas:** los endpoints usan
  referencias ACI/AISC y mantienen estado DRAFT. No equivalen a calculo NSR-10;
  sus factores, materiales y demandas requieren validacion especifica.

La regla de combinaciones y reduccion se contrasto con el [Decreto 926 de 2010,
NSR-10, Titulo B](https://www.cancilleria.gov.co/normograma/compilacion/docs/decreto_0926_2010.htm).

## Fuentes oficiales consultadas

- [Ley 400 de 1997 — Gestor Normativo de Función Pública](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=336)
- [Ley 1796 de 2016 — Gestor Normativo de Función Pública](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=78234)
- [Decreto 926 de 2010 — MinVivienda](https://www.minvivienda.gov.co/normativa/decreto-0926-2010)
- [Decreto 1401 de 2023 — MinVivienda](https://www.minvivienda.gov.co/normativa/decreto-1401-2023)
- [Decreto 1580 de 2023 — MinVivienda](https://www.minvivienda.gov.co/normativa/decreto-1580-2023)
