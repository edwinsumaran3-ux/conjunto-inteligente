from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from backend.app.api.deps import AuthContext, get_auth_context

router = APIRouter(prefix="/digital-twin/bim", tags=["digital-twin-bim-agents"])
logger = logging.getLogger(__name__)

MAX_DXF_BYTES = 10 * 1024 * 1024
MAX_AGENT_RESPONSE_BYTES = 1024 * 1024
AGENT_TIMEOUT_SECONDS = 300


def _safe_dxf_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = PurePosixPath(basename).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:80]
    return f"{safe_stem or 'plano'}.dxf"


async def _read_limited_body(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_DXF_BYTES:
                raise HTTPException(status_code=413, detail="El DXF supera el límite de 10 MiB.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length no válido.") from exc

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_DXF_BYTES:
            raise HTTPException(status_code=413, detail="El DXF supera el límite de 10 MiB.")
    if not content:
        raise HTTPException(status_code=400, detail="El archivo DXF está vacío.")
    return bytes(content)


def _post_to_agent(url: str, token: str, tenant_id: str, filename: str, content: bytes) -> dict:
    request = URLRequest(
        url,
        data=content,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/dxf",
            "X-Filename": filename,
            "X-Tenant-ID": tenant_id,
        },
        method="POST",
    )
    with urlopen(request, timeout=AGENT_TIMEOUT_SECONDS) as response:
        body = response.read(MAX_AGENT_RESPONSE_BYTES + 1)
        if len(body) > MAX_AGENT_RESPONSE_BYTES:
            raise ValueError("The CAD agent response exceeds 1 MiB.")
        result = json.loads(body)
        if not isinstance(result, dict) or result.get("status") != "analysis-only":
            raise ValueError("The CAD agent response did not match the analysis contract.")
        return result


@router.post("/cad/analyze")
async def analyze_cad_dxf(
    request: Request,
    x_filename: str = Header(..., alias="X-Filename", max_length=255),
    auth: AuthContext = Depends(get_auth_context),
) -> dict:
    if not x_filename.lower().endswith(".dxf"):
        raise HTTPException(status_code=415, detail="Este análisis automático admite archivos DXF.")

    agent_url = os.getenv("CAD_AGENT_URL", "").rstrip("/")
    agent_token = os.getenv("CAD_AGENT_TOKEN", "")
    if not agent_url or not agent_token:
        raise HTTPException(status_code=503, detail="El servicio local de agentes CAD no está configurado.")

    content = await _read_limited_body(request)
    safe_filename = _safe_dxf_filename(x_filename)
    try:
        return await asyncio.to_thread(
            _post_to_agent,
            f"{agent_url}/cad-bim/analyze",
            agent_token,
            auth.tenant_id,
            safe_filename,
            content,
        )
    except HTTPError as exc:
        logger.warning("CAD agent service returned HTTP %s", exc.code)
        if exc.code in {400, 413, 415, 422}:
            body = exc.read(MAX_AGENT_RESPONSE_BYTES + 1)
            detail = None
            if len(body) <= MAX_AGENT_RESPONSE_BYTES:
                try:
                    error_payload = json.loads(body)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    error_payload = None
                if isinstance(error_payload, dict) and isinstance(error_payload.get("detail"), str):
                    detail = error_payload["detail"][:500]
            raise HTTPException(
                status_code=exc.code,
                detail=detail or "El agente local rechazó el formato o contenido del DXF.",
            ) from exc
        raise HTTPException(status_code=503, detail="El servicio local de agentes CAD rechazó el análisis.") from exc
    except (TimeoutError, URLError) as exc:
        logger.warning("Local CAD agent service unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="No fue posible completar el análisis CAD local.") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        logger.warning("Local CAD agent returned an invalid response: %s", exc)
        raise HTTPException(status_code=502, detail="El servicio de agentes CAD devolvió una respuesta no válida.") from exc
