"""Restablecimiento de contraseña en el despliegue: solo administradores con el correo indicado."""
import asyncio, os, pathlib, sys
import pytest

URL = os.getenv("PHASE13_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="requiere PostgreSQL real")
ROOT = pathlib.Path(__file__).resolve().parents[3]
RAW = (URL or "").replace("postgresql+asyncpg://", "postgresql://", 1)


def test_restablece_solo_el_administrador_indicado(monkeypatch):
    import asyncpg
    sys.path.insert(0, str(ROOT / "scripts"))
    import apply_sql_migrations as M
    import bootstrap_tenant as B
    from backend.app.core.security import verify_password

    monkeypatch.setenv("MIGRATION_DATABASE_URL", RAW)
    monkeypatch.setenv("APP_DB_PASSWORD", "una-clave-larga-1234567890")
    monkeypatch.delenv("ADMIN_RESET_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_RESET_PASSWORD", raising=False)

    async def hashes():
        c = await asyncpg.connect(RAW)
        try: return {r["email"]: r["password_hash"] for r in await c.fetch("SELECT email,password_hash FROM users")}
        finally: await c.close()

    async def run():
        c = await asyncpg.connect(RAW); await c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"); await c.close()
        assert await M.main() == 0
        await B.bootstrap(RAW, "A", "admin-a@x.co", "clave-anterior-123")
        await B.bootstrap(RAW, "B", "admin-b@x.co", "clave-anterior-123")
        before = await hashes()

        monkeypatch.setenv("ADMIN_RESET_EMAIL", "Admin-A@x.co")
        monkeypatch.setenv("ADMIN_RESET_PASSWORD", "clave-nueva-456789")
        assert await M.main() == 0
        after = await hashes()
        assert verify_password("clave-nueva-456789", after["admin-a@x.co"])
        assert after["admin-b@x.co"] == before["admin-b@x.co"], "otro tenant no cambia"
        assert await M.main() == 0 and await hashes() == after, "repetir el despliegue no reescribe"

        monkeypatch.setenv("ADMIN_RESET_EMAIL", "nadie@x.co")
        with pytest.raises(RuntimeError, match="ningún administrador"): await M.main()
        monkeypatch.setenv("ADMIN_RESET_EMAIL", "admin-a@x.co")
        monkeypatch.setenv("ADMIN_RESET_PASSWORD", "corta")
        with pytest.raises(RuntimeError, match="12"): await M.main()
        assert await hashes() == after

    async def restore():   # las demás pruebas E2E se conectan como erp_app/erp_app
        c = await asyncpg.connect(RAW)
        try: await c.execute("ALTER ROLE erp_app PASSWORD 'erp_app'")
        finally: await c.close()

    try: asyncio.run(run())
    finally: asyncio.run(restore())
