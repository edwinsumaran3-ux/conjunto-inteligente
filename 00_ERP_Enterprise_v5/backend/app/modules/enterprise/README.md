# Integración enterprise del adjunto plataforma-enterprise

Este módulo integra utilidades compatibles sin sustituir módulos existentes:

- muros paramétricos y sólidos BIM primitivos;
- ejes, niveles y revisión semántica en memoria;
- dimensionamiento hidráulico, eléctrico y de gas preliminar;
- detección AABB de colisiones;
- tema y exportación BCF 2.1;
- gates de candidatos y promoción/reversión de modelos;
- cálculo de SLO y alertas;
- indicadores preliminares de vibración y RUL.

Las rutas están bajo `/api/v1/enterprise` y requieren autenticación JWT.

Restricciones:

- commits, temas BCF y registro de modelos son únicamente in-memory hasta
  incorporar migraciones y persistencia tenant-scoped;
- los cálculos MEP y estructurales son preliminares;
- las interfaces no certifican diseño, normativa, equipo ni seguridad;
- la validación profesional sigue siendo obligatoria;
- el arranque monolítico, mTLS real, streaming distribuido, ML aprobado,
  backups restaurados y hardware físico no quedan implementados por estos
  endpoints.
