# PLATAFORMA BIM ENTERPRISE — Nivel Superior

Transformación completa del documento maestro: producción operativa, con los 7 pilares
que estaban parciales ahora implementados:

| Pilar | Estado anterior | Estado ahora |
|---|---|---|
| Motor estructural | Geometría esquemática | Cálculo certificado: cargas, combinaciones, FEM, acero/concreto, cimentación |
| MEP real | Representaciones frontend | Dimensionamiento hidráulico/eléctrico verificable, redes, protecciones, gas |
| Autoría BIM | Visualizador pasivo | Editor paramétrico: familias, restricciones, versionado, comparación |
| Open BIM | Carga IFC básica | IFC 4.3 + 2x3, validación roundtrip, IDS, GUID/Psets preservados, BCF |
| Gemelo digital | Conceptos + endpoints | Streaming WebSocket, correlación ERP, mantenimiento predictivo |
| IA | Inferencia sin gobierno | RAG gobernado, entrenamiento aprobado, evaluación y promoción/reversión |
| Producción operativa | Compose parcial | Compose monolítica raíz, un comando levanta todo |

## Arranque en un solo comando

```bash
cp .env.example .env && docker compose up --build -d
```

Esto levanta: ERP (.NET + FastAPI), PostgreSQL+RLS, Redis, Mosquitto MQTT (mTLS),
motor estructural, motor MEP, servicio BIM authoring, servicio Open BIM,
gemelo digital, agentes IA gobernados, observabilidad (OTel/Prometheus/Grafana)
y frontend. Estado completo: http://localhost:8080/health
