# BIM Twin v2 integrado

El adjunto `plataforma-bim-twin-v2.zip` se conserva sin reemplazo en
`incoming-plataforma-bim-twin-v2`.

El ERP integra el circuito con PostgreSQL y RLS:

- importación IFC con IfcOpenShell y límite de 200 MB;
- elementos IFC, mallas, Psets y nivel;
- colisiones AABB candidatas;
- exportación BCF 2.1 con viewpoints;
- sensores vinculados a elementos;
- lecturas persistentes e histéresis de alarmas;
- reconocimiento humano de alarmas;
- WebSocket autenticado por tenant;
- interfaz estática adaptada a los endpoints del ERP.

Las rutas están bajo `/api/v1/bim-twin-v2`.

Limitaciones:

- la exportación IFC y la colisión requieren validación independiente;
- el visor es una representación triangular preliminar;
- las alarmas no sustituyen control físico ni seguridad industrial;
- los datos del gemelo no se presentan como reales hasta contar con dispositivos y commissioning.
