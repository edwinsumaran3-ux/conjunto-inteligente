from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
from uuid import UUID, uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.core.security import decode_access_token
from backend.app.modules.digital_twin.domain.bim_twin_v2 import build_bcf, extract_ifc_elements, find_collisions


router = APIRouter(prefix="/bim-twin-v2", tags=["bim-twin-v2"])
clients: dict[WebSocket, str] = {}


def _tenant(auth: AuthContext) -> UUID:
    return UUID(auth.tenant_id)


def _writer(auth: AuthContext) -> None:
    if not auth.roles.intersection({"admin", "engineer"}):
        raise HTTPException(403, "role does not permit BIM twin writes")


async def _broadcast(tenant_id: str, payload: dict) -> None:
    for socket, tenant in list(clients.items()):
        if tenant != tenant_id:
            continue
        try:
            await socket.send_json(payload)
        except Exception:
            clients.pop(socket, None)


class SensorIn(BaseModel):
    id: str = Field(pattern=r"^[\w-]{1,64}$")
    guid: str = Field(min_length=1, max_length=22)
    metric: str = Field(min_length=1, max_length=120)
    unit: str = Field(default="", max_length=32)
    lo: float
    hi: float


class ReadingIn(BaseModel):
    v: float = Field(allow_inf_nan=False)


@router.post("/ifc")
async def upload_ifc(
    file: UploadFile,
    model_key: str = "building",
    model_version: str = "v1",
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _writer(auth)
    content = await file.read(200 * 1024 * 1024 + 1)
    if len(content) > 200 * 1024 * 1024:
        raise HTTPException(413, "maximum IFC size is 200 MB")
    try:
        elements = extract_ifc_elements(content, file.filename or "model.ifc")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    tenant = _tenant(auth)
    digest = hashlib.sha256(content).hexdigest()
    await session.execute(
        text("""
            DELETE FROM twin_bim_elements
            WHERE tenant_id=:tenant AND model_key=:model_key AND model_version=:model_version
        """),
        {"tenant": tenant, "model_key": model_key, "model_version": model_version},
    )
    for element in elements:
        await session.execute(
            text("""
                INSERT INTO twin_bim_elements(
                  tenant_id,model_key,model_version,global_id,entity_type,name,level_name,
                  psets,mesh,content_sha256
                ) VALUES(
                  :tenant,:model_key,:model_version,:global_id,:entity_type,:name,:level_name,
                  CAST(:psets AS jsonb),CAST(:mesh AS jsonb),:digest
                )
            """),
            {
                "tenant": tenant,
                "model_key": model_key,
                "model_version": model_version,
                "global_id": element["global_id"],
                "entity_type": element["entity_type"],
                "name": element["name"],
                "level_name": element["level_name"],
                "psets": json.dumps(element["psets"], default=str),
                "mesh": json.dumps(element["mesh"]),
                "digest": digest,
            },
        )
    await session.commit()
    return {
        "elements": len(elements),
        "model_key": model_key,
        "model_version": model_version,
        "sha256": digest,
        "delivery_state": "DRAFT",
        "professional_validation_required": True,
    }


@router.get("/model")
async def model(
    model_key: str = "building",
    model_version: str = "v1",
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    rows = (await session.execute(
        text("""
            SELECT global_id,entity_type,name,level_name,psets,mesh
            FROM twin_bim_elements
            WHERE tenant_id=:tenant AND model_key=:model_key AND model_version=:model_version
            ORDER BY global_id
        """),
        {"tenant": _tenant(auth), "model_key": model_key, "model_version": model_version},
    )).mappings().all()
    return [
        {
            "guid": row["global_id"],
            "type": row["entity_type"],
            "name": row["name"] or "",
            "level": row["level_name"] or "",
            "psets": row["psets"],
            "mesh": row["mesh"],
        }
        for row in rows
    ]


@router.get("/clashes")
async def clashes(
    model_key: str = "building",
    model_version: str = "v1",
    tolerance: float = 0.01,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    rows = (await session.execute(
        text("""
            SELECT global_id,entity_type,name,mesh
            FROM twin_bim_elements
            WHERE tenant_id=:tenant AND model_key=:model_key AND model_version=:model_version
        """),
        {"tenant": _tenant(auth), "model_key": model_key, "model_version": model_version},
    )).mappings().all()
    elements = [
        {
            "global_id": row["global_id"],
            "entity_type": row["entity_type"],
            "name": row["name"] or "",
            "mesh": row["mesh"],
        }
        for row in rows
    ]
    collisions = find_collisions(elements, tolerance)
    return {
        "clashes": collisions,
        "count": len(collisions),
        "status": "candidate_clashes",
        "professional_validation_required": True,
    }


@router.get("/bcf")
async def bcf_export(
    model_key: str = "building",
    model_version: str = "v1",
    tolerance: float = 0.01,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    from fastapi.responses import Response

    collision_response = await clashes(model_key, model_version, tolerance, auth, session)
    content = build_bcf(collision_response["clashes"], auth.subject_id)
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="colisiones.bcfzip"',
            "x-professional-validation-required": "true",
            "x-delivery-state": "DRAFT",
        },
    )


@router.post("/sensors")
async def add_sensor(
    sensor: SensorIn,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _writer(auth)
    if not math.isfinite(sensor.lo) or not math.isfinite(sensor.hi) or sensor.lo >= sensor.hi:
        raise HTTPException(422, "lo debe ser menor que hi")
    tenant = _tenant(auth)
    exists = await session.scalar(
        text("SELECT 1 FROM twin_bim_elements WHERE tenant_id=:tenant AND global_id=:guid"),
        {"tenant": tenant, "guid": sensor.guid},
    )
    if not exists:
        raise HTTPException(404, "elemento IFC inexistente")
    await session.execute(
        text("""
            INSERT INTO twin_bim_sensors(
              tenant_id,sensor_key,global_id,metric,unit,low_value,high_value
            ) VALUES(:tenant,:key,:guid,:metric,:unit,:lo,:hi)
            ON CONFLICT(tenant_id,sensor_key) DO UPDATE SET
              global_id=EXCLUDED.global_id,metric=EXCLUDED.metric,unit=EXCLUDED.unit,
              low_value=EXCLUDED.low_value,high_value=EXCLUDED.high_value,updated_at=now()
        """),
        {
            "tenant": tenant,
            "key": sensor.id,
            "guid": sensor.guid,
            "metric": sensor.metric,
            "unit": sensor.unit,
            "lo": sensor.lo,
            "hi": sensor.hi,
        },
    )
    await session.commit()
    return sensor.model_dump() | {"delivery_state": "DRAFT"}


async def _ingest_reading(
    tenant: UUID,
    sensor_key: str,
    value: float,
    session: AsyncSession,
) -> dict:
    sensor = (await session.execute(
        text("""
            SELECT sensor_key,global_id,metric,unit,low_value,high_value
            FROM twin_bim_sensors
            WHERE tenant_id=:tenant AND sensor_key=:sensor
        """),
        {"tenant": tenant, "sensor": sensor_key},
    )).mappings().first()
    if not sensor:
        raise HTTPException(404, "sensor no registrado")
    observed_at = time.time()
    await session.execute(
        text("""
            INSERT INTO twin_bim_readings(tenant_id,sensor_key,observed_at,value)
            VALUES(:tenant,:sensor,to_timestamp(:observed),:value)
        """),
        {"tenant": tenant, "sensor": sensor_key, "observed": observed_at, "value": value},
    )

    active = (await session.execute(
        text("""
            SELECT id FROM twin_bim_alarms
            WHERE tenant_id=:tenant AND sensor_key=:sensor AND closed_at IS NULL
            ORDER BY opened_at DESC LIMIT 1
        """),
        {"tenant": tenant, "sensor": sensor_key},
    )).scalars().first()
    low = sensor["low_value"]
    high = sensor["high_value"]
    band = (high - low) * 0.02
    if active is None and not low <= value <= high:
        alarm_id = uuid4()
        await session.execute(
            text("""
                INSERT INTO twin_bim_alarms(
                  id,tenant_id,sensor_key,opened_at,closed_at,value
                ) VALUES(:id,:tenant,:sensor,to_timestamp(:observed),NULL,:value)
            """),
            {"id": alarm_id, "tenant": tenant, "sensor": sensor_key, "observed": observed_at, "value": value},
        )
        alarm_active = True
    elif active is not None and low + band <= value <= high - band:
        await session.execute(
            text("UPDATE twin_bim_alarms SET closed_at=to_timestamp(:observed) WHERE id=:alarm"),
            {"observed": observed_at, "alarm": active},
        )
        alarm_active = False
    else:
        alarm_active = active is not None
    await session.commit()
    payload = {
        "sensor": sensor_key,
        "guid": sensor["global_id"],
        "value": value,
        "ts": observed_at,
        "unit": sensor["unit"],
        "alarm": alarm_active,
    }
    await _broadcast(str(tenant), payload)
    return payload


@router.post("/sensors/{sensor_key}/readings")
async def post_reading(
    sensor_key: str,
    reading: ReadingIn,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _writer(auth)
    payload = await _ingest_reading(_tenant(auth), sensor_key, reading.v, session)
    return {"ok": True, **payload}


@router.get("/state")
async def state(
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    tenant = _tenant(auth)
    sensors = (await session.execute(
        text("""
            SELECT s.sensor_key,s.global_id,s.metric,s.unit,s.low_value,s.high_value,
                   (SELECT value FROM twin_bim_readings r
                    WHERE r.tenant_id=s.tenant_id AND r.sensor_key=s.sensor_key
                    ORDER BY observed_at DESC LIMIT 1) AS value
            FROM twin_bim_sensors s
            WHERE s.tenant_id=:tenant
            ORDER BY s.sensor_key
        """),
        {"tenant": tenant},
    )).mappings().all()
    alarms = (await session.execute(
        text("""
            SELECT a.id,a.sensor_key,a.opened_at,a.closed_at,a.value,a.acknowledged_by,s.global_id
            FROM twin_bim_alarms a
            JOIN twin_bim_sensors s
              ON s.tenant_id=a.tenant_id AND s.sensor_key=a.sensor_key
            WHERE a.tenant_id=:tenant AND a.closed_at IS NULL
            ORDER BY a.opened_at DESC
        """),
        {"tenant": tenant},
    )).mappings().all()
    return {
        "sensors": [
            {
                "id": row["sensor_key"],
                "guid": row["global_id"],
                "metric": row["metric"],
                "unit": row["unit"],
                "lo": row["low_value"],
                "hi": row["high_value"],
                "value": row["value"],
            }
            for row in sensors
        ],
        "alarms": [
            {
                "id": str(row["id"]),
                "sensor": row["sensor_key"],
                "guid": row["global_id"],
                "value": row["value"],
                "ack": str(row["acknowledged_by"]) if row["acknowledged_by"] else None,
            }
            for row in alarms
        ],
        "professional_validation_required": True,
        "delivery_state": "DRAFT",
    }


@router.post("/alarms/{alarm_id}/ack")
async def acknowledge_alarm(
    alarm_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _writer(auth)
    result = await session.execute(
        text("""
            UPDATE twin_bim_alarms
            SET acknowledged_by=:user_id,acknowledged_at=now()
            WHERE id=:alarm_id AND tenant_id=:tenant AND closed_at IS NULL
        """),
        {"alarm_id": alarm_id, "tenant": _tenant(auth), "user_id": UUID(auth.subject_id)},
    )
    if result.rowcount != 1:
        raise HTTPException(404, "alarm active not found")
    await session.commit()
    return {"ok": True}


@router.websocket("/ws")
async def live_websocket(websocket: WebSocket):
    await websocket.accept()
    try:
        token = await asyncio.wait_for(websocket.receive_text(), 5)
        claims = decode_access_token(token)
        tenant_id = str(UUID(claims["tenant_id"]))
        clients[websocket] = tenant_id
        while True:
            await websocket.receive_text()
    except (jwt.PyJWTError, asyncio.TimeoutError, ValueError, KeyError):
        await websocket.close(1008)
    except WebSocketDisconnect:
        pass
    finally:
        clients.pop(websocket, None)
