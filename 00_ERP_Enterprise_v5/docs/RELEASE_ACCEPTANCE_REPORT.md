# Release Acceptance Report

## 1. Identificacion

- Revision auditada: `e84c7d6 Add BIM MEP scope coverage`
- Rama: `fix/railway-uvloop-lock...origin/fix/railway-uvloop-lock`
- Estado: candidato tecnico RC-1
- Resultado: **NO CANDIDATO para construccion estructural autorizada**

## 2. Controles ejecutados

| Control | Estado | Evidencia |
|---|---|---|
| Compilacion Python | PASS | `compileall` completo sin errores |
| Dependencias | PASS | `pip check`: sin requisitos rotos |
| Suite de modulos backend | PASS | 269 aprobadas, 2 omitidas |
| Contratos centrales backend | PASS | 17 aprobadas |
| Contratos centrales backend | PASS | 17 aprobadas |
| Motor estructural y diseño v2 | PASS | 20 aprobadas |
| Gemelo digital | PASS | 113 aprobadas, 2 omitidas |
| Solver analitico | PASS | 17 aprobadas |
| API y criptografia | PASS | 15 aprobadas |
| BIM Converter v4 aislado | PASS | 57 aprobadas |
| Cross-check OpenSeesPy | PASS | Voladizo exacto en desplazamiento y rotacion |
| Healthz | PASS | HTTP 200 |
| Readinessz | PASS | HTTP 200 contra PostgreSQL 16 desechable con 26 migraciones |
| Alembic migration head | PASS | `0017_professional_validation_crypto` |
| Aplicacion migration 0017 | PASS | 26 SQL aplicados en PostgreSQL 16 desechable; pendientes: 0 |
| RLS tenant | PASS | Dos tenants probaron aislamiento en `professional_validation_records` |
| Flujo de propuestas estructurales | PASS | Requisitos, aceptación y entrega profesional implementados con estados controlados |
| RLS propuestas | PASS | Tenant B no vio propuestas del Tenant A |
| Identidad profesional | IMPLEMENTADO/PENDIENTE EXTERNO | Registro y vigencia implementados; verificación COPNIA requiere integración/consulta autorizada |
| RFC 3161 | IMPLEMENTADO/PENDIENTE TSA | Cliente integrado; necesita una TSA institucional configurada y certificado confiable |
| Registro JSON BIM | NOT_APPLICABLE/CONTROLADO | No se uso como registro autoritativo del ERP |

## 3. Suite no solapada

Las suites principales no se sumaron como una sola cifra sin verificar su alcance. Los conjuntos confirmados son:

- 269 pruebas de modulos backend.
- 17 contratos centrales.
- 20 estructural/diseno.
- 113 Digital Twin.
- 17 analiticas.
- 15 API/criptografia.
- 57 BIM Converter en el paquete aislado.

## 4. Omisiones

Las pruebas Digital Twin omitidas requieren instalaciones o interfaces externas no disponibles en la auditoria. No fueron removidas ni debilitadas.

## 4.1 Evidencia PostgreSQL real

- PostgreSQL 16 ejecutado en contenedor desechable.
- 26 migraciones SQL aplicadas.
- Verificacion posterior: `PENDING 0`.
- `/healthz`: HTTP 200.
- `/readyz`: HTTP 200 con `"database":"ok","schema":"ok"`.
- RLS:
  - Tenant B vio 0 registros antes de insertar.
  - Tenant B vio 1 registro despues de insertar el suyo.
  - Ningun registro del Tenant A fue visible al Tenant B.

## 5. Decision

La implementacion tecnica posee evidencia reproducible dentro de su dominio lineal, pero no queda aprobada para diseño certificado, certificacion sismica o autorizacion de construccion.
