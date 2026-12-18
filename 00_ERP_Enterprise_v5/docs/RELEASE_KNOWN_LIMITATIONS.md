# Known Release Limitations

## Certificado como fuera de alcance

- Analisis co-rotacional completo.
- Newton-Raphson y arc-length/Riks.
- Pushover e IDA.
- Plasticidad y contacto no lineal completos.
- Losas y muros shell certificados.
- Alabeo lateral-torsional completo.
- Espectro NSR-10 completo y deriva certificados.
- Interaccion completa suelo-estructura.
- Cimentaciones con asentamientos y momentos biaxiales completos.
- Revocacion CRL/OCSP completa y autoridad profesional local.

## Estados obligatorios

Los resultados deben conservar:

- `DRAFT`
- `PENDING_PROFESSIONAL_VALIDATION`
- `construction_authorized=false`

Los controles criptograficos solo demuestran integridad y correspondencia con una clave. No acreditan por si solos habilitacion profesional.

## Integraciones externas pendientes

- COPNIA: verificar matricula real requiere servicio o procedimiento autorizado.
- TSA: configurar `RFC3161_TSA_URL`, `RFC3161_CA_FILE`, certificado y politica.
- Construccion final: una propuesta profesional validada no autoriza obra hasta la aprobacion legal/local correspondiente.
