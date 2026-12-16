# bim_structural — motor estructural lineal para pórticos espaciales

Análisis lineal-elástico de primer orden de pórticos 3D (barras de 12 GDL, Euler-Bernoulli), con:

- Ensamble disperso (`scipy.sparse`) y **una sola factorización** para N casos de carga.
- Liberaciones de extremo (rótulas en `rx`, `ry`, `rz`) por condensación estática.
- Cargas nodales, distribuidas (locales o globales) y peso propio.
- Superposición lineal y **combinaciones NSR-10 B.2.4.2** (método de resistencia) con envolventes por barra.
- Detección de mecanismos (autovalores, hasta 1500 GDL libres) y verificación de equilibrio global.
- Router FastAPI (`POST /structural/solve`) con validación pydantic.

## Uso

```python
from bim_structural import *

m = Model()
m.add_material(Material("Concreto", E=2.5e10, nu=0.2, density=2400))
m.add_section(Section.rectangular("V30x50", b=0.30, h=0.50))
m.add_node("A", 0, 0, 0); m.add_node("B", 5, 0, 0)
m.add_member(Member("V1", "A", "B", "Concreto", "V30x50"))
m.add_support(Support.fixed_all("A"))

s = Solver(m)
D = s.solve_case(LoadCase("D", self_weight=True, member_global_q={"V1": (0, 0, -15e3)}))
L = s.solve_case(LoadCase("L", member_global_q={"V1": (0, 0, -8e3)}))
combos = build_combinations({"D": [D], "L": [L]})
print(envelope_member(s, combos, "V1")["My"])
```

Unidades: coherentes en todo el modelo (recomendado SI: m, N, Pa, N·m).

## Convenciones

- Eje local x: i→j. `ref_vector` fija el plano x-z (por defecto Z global; Y global si la barra es vertical).
- `Iy` gobierna la flexión en x-z, `Iz` en x-y. Viga horizontal con gravedad en -z: momento de flexión `My` negativo en tramo (sagging).
- `end_forces[barra]`: fuerzas que los nudos ejercen sobre la barra, ejes locales, orden `[i(6), j(6)]`.

## Verificación

`pytest` ejecuta 21 pruebas contra soluciones cerradas: voladizo (flexión en ambos planos, axial, torsión, peso propio), viga simple y empotrada con carga uniforme, viga Gerber con rótula, invariancia ante rotación de un pórtico espacial, equilibrio global de un pórtico aleatorio, superposición, mecanismos, validaciones y el endpoint API.
Un pórtico de 10 pisos / 2376 GDL se factoriza en ~0.1 s con equilibrio global a 1e-14.

## Límites declarados (no es un producto certificado)

- Sin deformación por cortante, P-Δ, no linealidad, alabeo, losas/muros (elementos placa-lámina), ni excentricidades rígidas de nudo.
- Sin diseño de elementos: **falta** Título C (concreto) y F (acero) de NSR-10, derivas, análisis modal espectral (Título A) y cimentaciones.
- Las combinaciones deben revisarse contra el texto oficial vigente de la NSR-10 antes de usarse en diseño.
- Para uso profesional, validar contra un software reconocido (SAP2000, ETABS, Robot) con 3 a 5 modelos de referencia propios y que un ingeniero firmante revise y apruebe los resultados.
- Por encima de 1500 GDL libres se omite el chequeo de mecanismos por autovalores (queda el chequeo por residuo).
