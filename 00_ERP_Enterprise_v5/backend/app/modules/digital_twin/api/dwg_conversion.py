"""Experimental, opt-in proxy for the isolated LibreDWG conversion worker."""
from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from backend.app.api.deps import get_auth_context

router = APIRouter(prefix="/digital-twin/bim", tags=["digital-twin-bim-conversion"])
logger = logging.getLogger(__name__)

MAX_DWG_BYTES = 25 * 1024 * 1024
MAX_DXF_BYTES = 100 * 1024 * 1024
CONVERTER_TIMEOUT_SECONDS = 120
_conversion_slot = asyncio.Semaphore(1)


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes"}


def _download_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = PurePosixPath(basename).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:80]
    return f"{safe_stem or 'plano'}.dxf"


def _converter_is_healthy(url: str) -> bool:
    try:
        with urlopen(f"{url}/health", timeout=2) as response:
            return response.status == 200 and response.read(16).strip() == b"ok"
    except (TimeoutError, URLError, OSError, ValueError) as exc:
        logger.warning("CAD converter health check failed: %s", type(exc).__name__)
        return False


async def _read_limited_body(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_DWG_BYTES:
                raise HTTPException(status_code=413, detail="El DWG supera el límite de 25 MiB.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length no válido.") from exc

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_DWG_BYTES:
            raise HTTPException(status_code=413, detail="El DWG supera el límite de 25 MiB.")
    if not content:
        raise HTTPException(status_code=400, detail="El archivo DWG está vacío.")
    return bytes(content)


def _post_to_converter(url: str, token: str, content: bytes) -> tuple[bytes, int]:
    request = URLRequest(
        url,
        data=content,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Worker-Token": token,
        },
        method="POST",
    )
    with urlopen(request, timeout=CONVERTER_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise HTTPError(url, response.status, "El conversor rechazó el archivo.", response.headers, None)
        dxf = response.read(MAX_DXF_BYTES + 1)
        if len(dxf) > MAX_DXF_BYTES:
            raise ValueError("El DXF convertido supera el límite de 100 MiB.")
        warning_count = int(response.headers.get("X-Conversion-Warnings", "0"))
        return dxf, warning_count


@router.get("/conversion/capabilities", dependencies=[Depends(get_auth_context)])
async def conversion_capabilities() -> dict[str, bool | str | None]:
    converter_url = os.getenv("DWG_CONVERTER_URL", "").rstrip("/")
    converter_token = os.getenv("DWG_CONVERTER_TOKEN", "")
    cad_agent_configured = bool(
        os.getenv("CAD_AGENT_URL", "").strip()
        and os.getenv("CAD_AGENT_TOKEN", "")
    )
    if not converter_url or not converter_token:
        return {
            "converter_available": False,
            "dxf_to_ifc_enabled": False,
            "dwg_to_dxf_enabled": False,
            "cad_agent_configured": cad_agent_configured,
            "reason": "not_configured",
        }

    converter_available = await asyncio.to_thread(_converter_is_healthy, converter_url)
    if not converter_available:
        return {
            "converter_available": False,
            "dxf_to_ifc_enabled": False,
            "dwg_to_dxf_enabled": False,
            "cad_agent_configured": cad_agent_configured,
            "reason": "unavailable",
        }

    dwg_enabled = _enabled(os.getenv("DWG_CONVERSION_ENABLED"))
    gpl_reviewed = _enabled(os.getenv("DWG_CONVERSION_GPL_REVIEWED"))
    reason = None
    if not dwg_enabled:
        reason = "dwg_disabled"
    elif not gpl_reviewed:
        reason = "gpl_review_required"

    return {
        "converter_available": True,
        "dxf_to_ifc_enabled": True,
        "dwg_to_dxf_enabled": dwg_enabled and gpl_reviewed,
        "cad_agent_configured": cad_agent_configured,
        "reason": reason,
    }


@router.post("/dwg/convert", dependencies=[Depends(get_auth_context)])
async def convert_dwg_to_dxf(
    request: Request,
    x_filename: str = Header(..., alias="X-Filename", max_length=255),
) -> Response:
    if not _enabled(os.getenv("DWG_CONVERSION_ENABLED")):
        raise HTTPException(status_code=503, detail="La conversión DWG experimental está desactivada.")
    if not _enabled(os.getenv("DWG_CONVERSION_GPL_REVIEWED")):
        raise HTTPException(status_code=503, detail="La conversión DWG requiere aprobación de revisión GPL antes de habilitarse.")
    if not x_filename.lower().endswith(".dwg"):
        raise HTTPException(status_code=415, detail="Este flujo solo admite archivos DWG.")

    converter_url = os.getenv("DWG_CONVERTER_URL", "").rstrip("/")
    converter_token = os.getenv("DWG_CONVERTER_TOKEN", "")
    if not converter_url or not converter_token:
        raise HTTPException(status_code=503, detail="El servicio conversor DWG no está configurado.")

    try:
        await asyncio.wait_for(_conversion_slot.acquire(), timeout=2)
    except TimeoutError as exc:
        raise HTTPException(status_code=429, detail="El conversor DWG está ocupado; vuelve a intentarlo.") from exc

    try:
        content = await _read_limited_body(request)
        try:
            dxf, warning_count = await asyncio.to_thread(
                _post_to_converter,
                f"{converter_url}/convert",
                converter_token,
                content,
            )
        except HTTPError as exc:
            if exc.code == 422:
                raise HTTPException(status_code=422, detail="LibreDWG no pudo convertir este dibujo.") from exc
            logger.warning("DWG converter returned HTTP %s", exc.code)
            raise HTTPException(status_code=502, detail="El servicio conversor DWG devolvió un error.") from exc
        except (TimeoutError, URLError) as exc:
            logger.warning("DWG converter unavailable: %s", type(exc).__name__)
            raise HTTPException(status_code=502, detail="No fue posible completar la conversión DWG.") from exc
        except ValueError as exc:
            logger.warning("DWG converter returned an invalid response: %s", exc)
            raise HTTPException(status_code=502, detail="El conversor devolvió un DXF no válido.") from exc
    finally:
        _conversion_slot.release()

    filename = _download_filename(x_filename)
    return Response(
        content=dxf,
        media_type="application/dxf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Conversion-Engine": "LibreDWG-0.14",
            "X-Conversion-Status": "experimental",
            "X-Conversion-Warnings": str(warning_count),
        },
    )
