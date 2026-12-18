# Release Deployment Runbook

## Precondiciones

1. Instalar dependencias desde `requirements.txt`.
2. Configurar `MIGRATION_DATABASE_URL`, `DATABASE_URL`, `APP_DB_ROLE`, `APP_DB_PASSWORD`, `JWT_SECRET_KEY` y secretos requeridos.
3. Crear una copia PostgreSQL de pruebas.
4. Confirmar que Alembic presenta un solo head:

```powershell
python -m alembic heads
```

Resultado esperado: `0017_professional_validation_crypto`.

## Migraciones

Ejecutar primero en prueba:

```powershell
python scripts/apply_sql_migrations.py --check
python scripts/apply_sql_migrations.py
```

No ejecutar migraciones directamente sobre produccion hasta comprobar RLS y backup.

## Inicio

1. Arrancar Redis/PostgreSQL.
2. Aplicar migraciones.
3. Arrancar API.
4. Verificar `GET /healthz`.
5. Verificar `GET /readyz`.
6. Ejecutar una conversion DXF y un solve estructural.
7. Verificar hashes y aislamiento de tenant.
