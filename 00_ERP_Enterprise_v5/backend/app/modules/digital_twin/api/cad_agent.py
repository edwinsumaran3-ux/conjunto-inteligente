from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import http.client
import json
import logging
import math
import os
import re
import tempfile
from io import BytesIO
from pathlib import PurePosixPath
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from backend.app.api.deps import AuthContext, get_auth_context

router = APIRouter(prefix="/digital-twin/bim", tags=["digital-twin-bim-agents"])
logger = logging.getLogger(__name__)

MAX_DXF_BYTES = 100 * 1024 * 1024
MAX_AGENT_RESPONSE_BYTES = 1024 * 1024
MAX_SIGNED_ANALYSIS_BYTES = MAX_AGENT_RESPONSE_BYTES + 1024
AGENT_TIMEOUT_SECONDS = 300
REQUIRED_CAD_AGENT_NAMES = frozenset({
    "cad_drawing_analyst",
    "bim_arch_structure",
    "bim_mep",
    "bim_site",
})


def _normalize_signature_value(value: Any) -> Any:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("CAD agent analysis contains a non-finite number.")
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return {key: _normalize_signature_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize_signature_value(item) for item in value]
    return value


def _agent_analysis_signing_payload(analysis: dict, tenant_id: str) -> bytes:
    unsigned_analysis = {
        key: value
        for key, value in analysis.items()
        if key not in {"integrity_payload", "integrity_signature"}
    }
    return json.dumps(
        {
            "analysis": _normalize_signature_value(unsigned_analysis),
            "tenant_id": tenant_id,
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sign_agent_analysis_payload(payload: bytes, token: str) -> str:
    return hmac.new(token.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_agent_analysis(analysis: dict, token: str, tenant_id: str) -> str:
    payload = _agent_analysis_signing_payload(analysis, tenant_id)
    return _sign_agent_analysis_payload(payload, token)


def create_agent_analysis_envelope(
    analysis: dict, token: str, tenant_id: str,
) -> dict[str, str]:
    payload = _agent_analysis_signing_payload(analysis, tenant_id)
    return {
        "integrity_payload": base64.b64encode(payload).decode("ascii"),
        "integrity_signature": _sign_agent_analysis_payload(payload, token),
    }


def verify_agent_analysis_signature(
    analysis: dict, token: str, tenant_id: str, signature: object,
) -> bool:
    if not token or not isinstance(signature, str):
        return False
    try:
        expected = sign_agent_analysis(analysis, token, tenant_id)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(expected, signature)


def verify_agent_analysis_envelope(
    encoded_payload: object, token: str, tenant_id: str, signature: object,
) -> dict | None:
    if not token or not isinstance(encoded_payload, str) or not isinstance(signature, str):
        return None
    max_encoded_bytes = ((MAX_SIGNED_ANALYSIS_BYTES + 2) // 3) * 4
    if len(encoded_payload) > max_encoded_bytes:
        return None
    try:
        payload = base64.b64decode(encoded_payload.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError):
        return None
    if len(payload) > MAX_SIGNED_ANALYSIS_BYTES:
        return None
    expected = _sign_agent_analysis_payload(payload, token)
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        signed = json.loads(payload)
        if (
            not isinstance(signed, dict)
            or signed.get("tenant_id") != tenant_id
            or not isinstance(signed.get("analysis"), dict)
        ):
            return None
        analysis = signed["analysis"]
        if _agent_analysis_signing_payload(analysis, tenant_id) != payload:
            return None
    except (TypeError, ValueError, UnicodeDecodeError):
        return None
    return analysis


def _safe_dxf_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = PurePosixPath(basename).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:80]
    return f"{safe_stem or 'plano'}.dxf"


async def _read_limited_body_to_file(request: Request) -> tuple[Path, str]:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_DXF_BYTES:
                raise HTTPException(status_code=413, detail="El DXF supera el límite de 100 MiB.")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length no válido.") from exc

    upload = tempfile.NamedTemporaryFile(
        prefix="cad-agent-", suffix=".dxf", delete=False,
    )
    path = Path(upload.name)
    source_sha256 = hashlib.sha256()
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_DXF_BYTES:
                raise HTTPException(status_code=413, detail="El DXF supera el límite de 100 MiB.")
            upload.write(chunk)
            source_sha256.update(chunk)
        upload.close()
    except Exception:
        upload.close()
        path.unlink(missing_ok=True)
        raise
    if size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="El archivo DXF está vacío.")
    return path, source_sha256.hexdigest()


def _post_to_agent(
    url: str,
    token: str,
    tenant_id: str,
    filename: str,
    content_path: Path,
    source_sha256: str,
) -> dict:
    parsed = urlsplit(url)
    connection_type = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    connection = connection_type(parsed.hostname, parsed.port, timeout=AGENT_TIMEOUT_SECONDS)
    request_path = parsed.path or "/"
    if parsed.query:
        request_path = f"{request_path}?{parsed.query}"
    file_size = content_path.stat().st_size
    try:
        connection.putrequest("POST", request_path, skip_host=True)
        connection.putheader("Host", parsed.netloc)
        connection.putheader("Authorization", f"Bearer {token}")
        connection.putheader("Content-Type", "application/dxf")
        connection.putheader("X-Filename", filename)
        connection.putheader("X-Tenant-ID", tenant_id)
        connection.putheader("Content-Length", str(file_size))
        connection.endheaders()
        with content_path.open("rb") as stream:
            while chunk := stream.read(64 * 1024):
                connection.send(chunk)
        response = connection.getresponse()
        body = response.read(MAX_AGENT_RESPONSE_BYTES + 1)
    finally:
        connection.close()
    if response.status != 200:
        raise HTTPError(url, response.status, response.reason, response.headers, BytesIO(body))
    if len(body) > MAX_AGENT_RESPONSE_BYTES:
        raise ValueError("The CAD agent response exceeds 1 MiB.")
    result = json.loads(body)
    if not isinstance(result, dict) or result.get("status") != "analysis-only":
        raise ValueError("The CAD agent response did not match the analysis contract.")
    source = result.get("source")
    if not isinstance(source, dict) or source.get("sha256") != source_sha256:
        raise ValueError("The CAD agent response does not match the submitted DXF.")
    if (
        result.get("professional_validation_required") is not True
        or result.get("professional_validation_status") != "PENDING_PROFESSIONAL_VALIDATION"
    ):
        raise ValueError("The CAD agent response is missing required professional validation.")
    agents = result.get("agents")
    if not isinstance(agents, list) or len(agents) != len(REQUIRED_CAD_AGENT_NAMES):
        raise ValueError("The CAD agent response does not contain all required agent reports.")
    names = set()
    for agent in agents:
        if (
            not isinstance(agent, dict)
            or not isinstance(agent.get("agent"), str)
            or not agent["agent"].strip()
            or agent["agent"] in names
            or agent.get("status") != "analysis-only"
            or not isinstance(agent.get("report"), str)
            or not agent["report"].strip()
            or agent.get("requires_human_review") is not True
            or agent.get("professional_validation_required") is not True
            or agent.get("professional_validation_status") != "PENDING_PROFESSIONAL_VALIDATION"
        ):
            raise ValueError("The CAD agent response is missing a required agent report.")
        names.add(agent["agent"])
    if names != REQUIRED_CAD_AGENT_NAMES:
        raise ValueError("The CAD agent response does not contain all required agent reports.")
    if result.get("ifc_generated") is not False:
        raise ValueError("The CAD agent response violated the analysis-only contract.")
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

    content_path, source_sha256 = await _read_limited_body_to_file(request)
    safe_filename = _safe_dxf_filename(x_filename)
    try:
        analysis = await asyncio.to_thread(
            _post_to_agent,
            f"{agent_url}/cad-bim/analyze",
            agent_token,
            auth.tenant_id,
            safe_filename,
            content_path,
            source_sha256,
        )
        analysis.update(create_agent_analysis_envelope(
            analysis, agent_token, auth.tenant_id,
        ))
        return analysis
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
    finally:
        content_path.unlink(missing_ok=True)
