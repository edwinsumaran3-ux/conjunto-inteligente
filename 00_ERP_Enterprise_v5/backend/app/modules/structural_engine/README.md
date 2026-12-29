# Motor estructural integrado

El paquete `bim_structural` conserva el motor adjunto de pórticos espaciales:
rigidez lineal, cargas nodales/distribuidas, peso propio, liberaciones de extremo,
mecanismos, equilibrio, superposición y envolventes.

El ERP expone:

- `POST /api/v1/structural/solve`
- `GET /api/v1/structural/capabilities`

Ambos requieren autenticación JWT del ERP. Todos los resultados devuelven
`DRAFT` y `PENDING_PROFESSIONAL_VALIDATION`. No realizan diseño de elementos ni
generan aprobación profesional.

Limitaciones vigentes:

- primer orden lineal elástico;
- Euler-Bernoulli sin cortante;
- sin P-Δ, no linealidad ni alabeo;
- sin losas, muros, cimentaciones ni diseño por Títulos C/F;
- sin deriva ni análisis espectral;
- las combinaciones NSR-10 deben verificarse contra el texto vigente y una revisión profesional.
- la API publica los roles de carga sin caso como pendientes de confirmacion; su ausencia no implica que la accion sea cero.
- la reduccion opcional de carga viva B.2.4.2.2 se rechaza en la API hasta capturar y validar el uso y la carga viva nominal que determinan sus excepciones.
