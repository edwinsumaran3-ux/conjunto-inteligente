"""Restablece la contraseña olvidada de un administrador durante el despliegue.
Se activa solo si están ADMIN_RESET_EMAIL y ADMIN_RESET_PASSWORD (12+ caracteres); sin ellas no hace nada.
La ejecuta apply_sql_migrations.py con el rol propietario. Después de ingresar, borra ambas variables."""
from __future__ import annotations

import os

import asyncpg

from backend.app.core.security import hash_password, verify_password


async def reset_admin_password(conn: asyncpg.Connection) -> None:
    email = os.getenv("ADMIN_RESET_EMAIL", "").strip().casefold()
    password = os.getenv("ADMIN_RESET_PASSWORD", "")
    if not email and not password:
        return
    if not email or len(password) < 12:
        raise RuntimeError("Para restablecer se requieren ADMIN_RESET_EMAIL y ADMIN_RESET_PASSWORD (12+ caracteres)")

    async with conn.transaction():
        admins = await conn.fetch(
            "SELECT u.id, u.tenant_id, u.password_hash FROM users u "
            "JOIN user_roles ur ON ur.user_id=u.id "
            "JOIN roles r ON r.id=ur.role_id AND r.tenant_id=u.tenant_id "
            "WHERE lower(u.email)=$1 AND r.name='admin' AND u.is_active",
            email,
        )
        if not admins:
            raise RuntimeError("ADMIN_RESET_EMAIL no corresponde a ningún administrador activo")
        for admin in admins:
            tenant_id = str(admin["tenant_id"])
            if verify_password(password, admin["password_hash"]):
                print(f"ADMIN_PASSWORD_UNCHANGED tenant_id={tenant_id} user_id={admin['id']}")
                continue
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", tenant_id)
            await conn.execute("UPDATE users SET password_hash=$1 WHERE id=$2", hash_password(password), admin["id"])
            print(f"ADMIN_PASSWORD_RESET tenant_id={tenant_id} user_id={admin['id']}")
