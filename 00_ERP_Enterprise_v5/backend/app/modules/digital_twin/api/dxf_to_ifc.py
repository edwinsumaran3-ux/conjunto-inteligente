from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, urlopen

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.modules.digital_twin.api.cad_agent import (
    verify_agent_analysis_envelope,
    verify_agent_analysis_signature,
)

router = APIRouter(prefix="/digital-twin/bim", tags=["digital-twin-bim-conversion"])
logger = logging.getLogger(__name__)

MAX_DXF_BYTES = 100 * 1024 * 1024
MAX_PLAN_PDF_BYTES = 50 * 1024 * 1024
MAX_PLAN_BUNDLE_BYTES = MAX_DXF_BYTES + MAX_PLAN_PDF_BYTES + 1024 * 1024
MAX_IFC_BYTES = 150 * 1024 * 1024
MAX_BIM_PRO_BYTES = 200 * 1024 * 1024
MAX_CONVERSION_REPORT_BYTES = 16 * 1024 * 1024
MAX_CAD_AGENT_ANALYSIS_BYTES = 2 * 1024 * 1024
IFC_ENTITY_BATCH_MAX_BYTES = 1024 * 1024
IFC_ENTITY_BATCH_MAX_ROWS = 500
CONVERTER_TIMEOUT_SECONDS = 300
BIM_PRO_VERSION = "2.7.9"
ROOF_CONFIGURATIONS = {
    "pitched",
    "residential-slabs-015",
    "residential-slabs-015-pitched",
    "none",
}


async def _insert_ifc_entities_in_batches(
    session: AsyncSession,
    tenant: UUID,
    model_version_id: UUID,
    entity_rows: list[dict],
) -> None:
    statement = text(
        """
        INSERT INTO twin_ifc_entities(
            tenant_id, model_version_id, express_id, entity_type,
            global_id, name, object_type, attributes, properties, node_id
        )
        SELECT :tenant, :model_version, x.express_id, x.entity_type,
               x.global_id, x.name, x.object_type, x.attributes::jsonb,
               x.properties::jsonb, x.node_id::uuid
        FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
            express_id int, entity_type text, global_id text, name text,
            object_type text, attributes jsonb, properties jsonb, node_id text
        )
        """
    )
    batch: list[str] = []
    batch_bytes = 2

    async def insert_batch() -> None:
        await session.execute(
            statement,
            {
                "tenant": tenant,
                "model_version": model_version_id,
                "rows": "[" + ",".join(batch) + "]",
            },
        )

    for row in entity_rows:
        serialized_row = json.dumps(row, separators=(",", ":"))
        row_bytes = len(serialized_row.encode("utf-8"))
        if row_bytes + 2 > IFC_ENTITY_BATCH_MAX_BYTES:
            raise HTTPException(
                status_code=502,
                detail="Una entidad IFC excede el tamaño máximo de inserción.",
            )
        if batch and (
            len(batch) >= IFC_ENTITY_BATCH_MAX_ROWS
            or batch_bytes + 1 + row_bytes > IFC_ENTITY_BATCH_MAX_BYTES
        ):
            await insert_batch()
            batch.clear()
            batch_bytes = 2
        if batch:
            batch_bytes += 1
        batch.append(serialized_row)
        batch_bytes += row_bytes

    if batch:
        await insert_batch()


def _map_express_to_node(
    entity_node_ids: dict[int, UUID],
    entity_by_express: dict[int, dict],
    node_mapping_rows: list,
) -> dict[int, UUID]:
    # Índice por código: cruzar ambas listas fila a fila es cuadrático y con
    # modelos grandes bloqueaba el proceso durante minutos.
    node_by_code = {node["code"]: node["id"] for node in node_mapping_rows}
    mapping = {}
    for express_id in entity_node_ids:
        code = f"IFC:{entity_by_express[express_id]['global_id']}"
        if code in node_by_code:
            mapping[express_id] = UUID(str(node_by_code[code]))
    return mapping


def _safe_stem(filename: str) -> str:
    stem = PurePosixPath(filename.replace("\\", "/")).stem
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-")
    return safe[:80] or "plan"


def _model_version(
    source_sha256: str,
    pro: bool,
    unit_override: str = "header",
    roof_configuration: str = "none",
    unit_selection_mode: str = "manual",
    reference_pdf_sha256: str | None = None,
) -> str:
    if not pro:
        return f"dxf-{source_sha256[:12]}-standard"

    roof_codes = {
        "none": "none",
        "pitched": "pitched",
        "residential-slabs-015": "rs015",
        "residential-slabs-015-pitched": "rs015p",
    }
    unit_codes = {"header": "h", "m": "m", "mm": "mm"}
    conversion_version = (
        f"bimpro-{BIM_PRO_VERSION}-r{roof_codes[roof_configuration]}"
        f"-u{unit_codes[unit_override]}-s{unit_selection_mode[0]}"
    )
    pdf_revision = f"-pdf-{reference_pdf_sha256[:12]}" if reference_pdf_sha256 else ""
    return f"dxf-{source_sha256[:12]}-{conversion_version}{pdf_revision}"


def _validate_cad_agent_analysis(analysis: object, source_sha256: str) -> dict:
    if not isinstance(analysis, dict) or analysis.get("status") != "analysis-only":
        raise HTTPException(status_code=422, detail="El análisis de agentes no cumple el contrato esperado.")
    source = analysis.get("source")
    if not isinstance(source, dict) or source.get("sha256") != source_sha256:
        raise HTTPException(status_code=409, detail="El análisis de agentes no corresponde a este DXF.")
    agents = analysis.get("agents")
    if not isinstance(agents, list) or not agents:
        raise HTTPException(status_code=422, detail="Faltan los informes de los agentes CAD.")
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
        ):
            raise HTTPException(status_code=422, detail="Falta un informe válido de un agente CAD.")
        names.add(agent["agent"])
    if analysis.get("ifc_generated") is not False:
        raise HTTPException(status_code=422, detail="El análisis de agentes no cumple el contrato de solo análisis.")
    return analysis


def _converter_engine(
    pro: bool,
    unit_override: str = "header",
    roof_configuration: str = "none",
    unit_selection_mode: str = "manual",
    reference_pdf_sha256: str | None = None,
) -> str:
    engine = (
        f"ezdxf-1.4.5+IfcOpenShell-0.9.0+BIMPro-{BIM_PRO_VERSION}"
        if pro else "ezdxf-1.4.5+IfcOpenShell-0.9.0"
    )
    if pro and unit_override != "header":
        engine += f"+units-{unit_override}"
    if pro:
        engine += f"+unit-selection-{unit_selection_mode}"
        engine += f"+roof-{roof_configuration}"
        if reference_pdf_sha256:
            engine += f"+pdf-{reference_pdf_sha256[:12]}"
    return engine


async def _read_limited_body(
    request: Request,
    max_bytes: int = MAX_DXF_BYTES,
    document_label: str = "DXF",
) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"El {document_label} supera el límite permitido.",
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length no válido.") from exc

    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"El {document_label} supera el límite permitido.",
            )
    if not content:
        raise HTTPException(status_code=400, detail="El archivo DXF está vacío.")
    return bytes(content)


def _unpack_plan_bundle(content: bytes) -> tuple[bytes, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            entries = bundle.infolist()
            names = [entry.filename for entry in entries]
            if (
                len(names) != len(set(names))
                or set(names) != {"source.dxf", "reference.pdf"}
                or any(
                    entry.is_dir()
                    or entry.flag_bits & 1
                    or entry.external_attr >> 16 & 0o170000 == 0o120000
                    for entry in entries
                )
            ):
                raise ValueError(
                    "El ZIP debe contener solo source.dxf y reference.pdf."
                )
            sizes = {entry.filename: entry.file_size for entry in entries}
            if (
                not 0 < sizes["source.dxf"] <= MAX_DXF_BYTES
                or not 0 < sizes["reference.pdf"] <= MAX_PLAN_PDF_BYTES
                or sum(sizes.values()) > MAX_DXF_BYTES + MAX_PLAN_PDF_BYTES
                or any(
                    entry.compress_size == 0 and entry.file_size > 0
                    or entry.compress_size > 0
                    and entry.file_size / entry.compress_size > 100
                    for entry in entries
                )
            ):
                raise ValueError("El ZIP de planos excede los límites permitidos.")
            dxf_content = bundle.read("source.dxf")
            pdf_content = bundle.read("reference.pdf")
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError("El paquete de planos no es un ZIP válido.") from exc
    if not pdf_content.startswith(b"%PDF-"):
        raise ValueError("reference.pdf no tiene una firma PDF válida.")
    return dxf_content, pdf_content


def _post_to_converter(
    url: str, token: str, content: bytes, filename: str = "source.dxf",
) -> tuple[bytes, dict]:
    request = URLRequest(
        url,
        data=content,
        headers={
            "Content-Type": "application/dxf",
            "X-Worker-Token": token,
            "X-Filename": filename,
        },
        method="POST",
    )
    with urlopen(request, timeout=CONVERTER_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise HTTPError(url, response.status, "El conversor rechazó el archivo.", response.headers, None)
        output = response.read(MAX_IFC_BYTES + 1)
        if len(output) > MAX_IFC_BYTES:
            raise ValueError("El IFC convertido supera el límite de 150 MiB.")
        encoded_report = response.headers.get("X-Conversion-Report")
        if not encoded_report:
            raise ValueError("El conversor no devolvió el informe de calidad.")
        report = json.loads(base64.b64decode(encoded_report, validate=True).decode("utf-8"))
        if not isinstance(report, dict):
            raise ValueError("El informe de conversión no es válido.")
        return output, report


def _post_to_converter_pro(
    url: str,
    token: str,
    content: bytes,
    unit_override: str = "header",
    roof_configuration: str = "none",
    unit_selection_mode: str = "manual",
    filename: str = "source.dxf",
    reference_pdf: bytes | None = None,
) -> tuple[bytes, bytes, dict]:
    request_content = content
    request_url = url
    content_type = "application/dxf"
    if reference_pdf is not None:
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("source.dxf", content)
            bundle.writestr("reference.pdf", reference_pdf)
        request_content = archive.getvalue()
        request_url = url.rsplit("/", 1)[0] + "/convert-ifc-pro-with-plan"
        content_type = "application/zip"
    request = URLRequest(
        request_url,
        data=request_content,
        headers={
            "Content-Type": content_type,
            "X-Worker-Token": token,
            "X-Unit-Override": unit_override,
            "X-Roof-Configuration": roof_configuration,
            "X-Unit-Selection-Mode": unit_selection_mode,
            "X-Filename": filename,
        },
        method="POST",
    )
    with urlopen(request, timeout=CONVERTER_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise HTTPError(url, response.status, "El conversor rechazó el archivo.", response.headers, None)
        payload = response.read(MAX_BIM_PRO_BYTES + 1)
        if len(payload) > MAX_BIM_PRO_BYTES:
            raise ValueError("El paquete BIM Pro supera el límite de 200 MiB.")
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
                output = bundle.read("model.ifc")
                viewer_html = bundle.read("viewer.html")
                report_info = bundle.getinfo("report.json")
                if report_info.file_size > MAX_CONVERSION_REPORT_BYTES:
                    raise ValueError("El informe de conversión supera el límite de 16 MiB.")
                report = json.loads(bundle.read("report.json").decode("utf-8"))
        except (KeyError, zipfile.BadZipFile, UnicodeDecodeError) as exc:
            raise ValueError("El paquete BIM Pro no contiene un informe válido.") from exc
        if not isinstance(report, dict):
            raise ValueError("El informe de conversión no es válido.")
        if len(output) > MAX_IFC_BYTES:
            raise ValueError("El IFC convertido supera el límite de 150 MiB.")
        if not viewer_html:
            raise ValueError("El visor BIM Pro está vacío.")
        return output, viewer_html, report


def _post_to_converter_preflight(
    url: str, token: str, content: bytes, filename: str,
) -> dict:
    request = URLRequest(
        url,
        data=content,
        headers={
            "Content-Type": "application/dxf",
            "X-Worker-Token": token,
            "X-Filename": filename,
        },
        method="POST",
    )
    with urlopen(request, timeout=CONVERTER_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise HTTPError(url, response.status, "El conversor rechazó el preanálisis.", response.headers, None)
        payload = response.read(1_048_577)
        if len(payload) > 1_048_576:
            raise ValueError("El informe de preanálisis supera el límite de 1 MiB.")
        report = json.loads(payload.decode("utf-8"))
        if not isinstance(report, dict) or report.get("report_version") != "dxf-preflight-v1":
            raise ValueError("El informe de preanálisis no cumple el contrato esperado.")
        return report


@router.post("/dxf/preflight")
async def preflight_dxf(
    request: Request,
    x_filename: str = Header(..., alias="X-Filename", max_length=255),
    auth: AuthContext = Depends(get_auth_context),
) -> dict:
    if not x_filename.lower().endswith(".dxf"):
        raise HTTPException(status_code=415, detail="El preanálisis solo admite archivos DXF.")
    converter_url = os.getenv("DWG_CONVERTER_URL", "").rstrip("/")
    converter_token = os.getenv("DWG_CONVERTER_TOKEN", "")
    if not converter_url or not converter_token:
        raise HTTPException(status_code=503, detail="El servicio conversor IFC no está configurado.")
    content = await _read_limited_body(request)
    try:
        return await asyncio.to_thread(
            _post_to_converter_preflight,
            f"{converter_url}/preflight",
            converter_token,
            content,
            _safe_stem(x_filename) + ".dxf",
        )
    except HTTPError as exc:
        logger.warning("DXF preflight service returned HTTP %s", exc.code)
        raise HTTPException(
            status_code=exc.code if exc.code in {413, 415, 422} else 502,
            detail="El servicio de preanálisis no pudo procesar el DXF.",
        ) from exc
    except (TimeoutError, URLError) as exc:
        logger.warning("DXF preflight service unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="No fue posible completar el preanálisis DXF.") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        logger.warning("DXF preflight service returned an invalid response: %s", exc)
        raise HTTPException(status_code=502, detail="El servicio de preanálisis devolvió un informe no válido.") from exc


@router.post(
    "/dxf/to-ifc",
    status_code=201,
    description=(
        "Para BIM Pro acepta DXF directo o un ZIP application/zip con exactamente "
        "source.dxf y reference.pdf. El PDF se reporta como referencia y requiere "
        "validación humana; no reemplaza ni modifica la geometría DXF."
    ),
)
async def convert_dxf_to_ifc(
    request: Request,
    x_filename: str = Header(..., alias="X-Filename", max_length=255),
    pro: bool = Query(False),
    unit_override: str = Query("header"),
    roof_configuration: str = Query("none"),
    unit_selection_mode: str = Query("manual"),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    if not x_filename.lower().endswith(".dxf"):
        raise HTTPException(status_code=415, detail="Este flujo solo admite archivos DXF.")
    if unit_override not in {"header", "m", "mm"}:
        raise HTTPException(status_code=422, detail="La unidad debe ser header, m o mm.")
    if unit_selection_mode not in {"automatic", "manual", "declared"}:
        raise HTTPException(status_code=422, detail="El modo de selección de unidades no es válido.")
    if not pro and unit_override != "header":
        raise HTTPException(status_code=400, detail="La selección de unidades solo aplica a BIM Pro.")
    if roof_configuration not in ROOF_CONFIGURATIONS:
        raise HTTPException(status_code=422, detail="La configuración de cubierta seleccionada no es válida.")
    if not pro and roof_configuration != "none":
        raise HTTPException(status_code=400, detail="La configuración de cubierta solo aplica a BIM Pro.")

    converter_url = os.getenv("DWG_CONVERTER_URL", "").rstrip("/")
    converter_token = os.getenv("DWG_CONVERTER_TOKEN", "")
    if not converter_url or not converter_token:
        raise HTTPException(status_code=503, detail="El servicio conversor IFC no está configurado.")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    reference_pdf = None
    if content_type == "application/zip":
        if not pro:
            raise HTTPException(
                status_code=415,
                detail="El paquete DXF/PDF solo se admite en la conversión BIM Pro.",
            )
        bundle = await _read_limited_body(
            request, MAX_PLAN_BUNDLE_BYTES, "paquete DXF/PDF",
        )
        try:
            content, reference_pdf = _unpack_plan_bundle(bundle)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        content = await _read_limited_body(request)
    source_sha256 = hashlib.sha256(content).hexdigest()
    reference_pdf_sha256 = (
        hashlib.sha256(reference_pdf).hexdigest()
        if reference_pdf is not None else None
    )
    tenant = UUID(auth.tenant_id)
    converter_engine = _converter_engine(
        pro, unit_override, roof_configuration, unit_selection_mode,
        reference_pdf_sha256,
    )
    existing = (
        await session.execute(
            text(
                """
                SELECT c.id, c.model_version_id, c.output_filename, c.output_sha256,
                       c.output_size_bytes, c.report,
                       c.viewer_html IS NOT NULL AS has_viewer,
                       c.converted_entity_count, d.id AS cde_document_id
                FROM twin_bim_conversions c
                LEFT JOIN twin_cde_documents d
                  ON d.tenant_id=c.tenant_id AND d.model_version_id=c.model_version_id
                WHERE c.tenant_id=:tenant AND c.source_sha256=:sha
                  AND c.converter_engine=:engine
                """
            ),
            {"tenant": tenant, "sha": source_sha256, "engine": converter_engine},
        )
    ).mappings().first()
    if existing:
        return {
            "conversion_id": str(existing["id"]),
            "model_version_id": str(existing["model_version_id"]),
            "cde_document_id": str(existing["cde_document_id"]) if existing["cde_document_id"] else None,
            "filename": existing["output_filename"],
            "sha256": existing["output_sha256"],
            "size_bytes": existing["output_size_bytes"],
            "entity_count": existing["converted_entity_count"],
            "report": dict(existing["report"]),
            "viewer_url": f"/api/v1/digital-twin/bim/conversions/{existing['id']}/viewer" if existing["has_viewer"] else None,
            "idempotent": True,
        }

    try:
        converter_call = _post_to_converter_pro if pro else _post_to_converter
        converter_url = f"{converter_url}/convert-ifc-pro" if pro else f"{converter_url}/convert-ifc"
        converter_args = (
            converter_url, converter_token, content, unit_override, roof_configuration,
            unit_selection_mode, x_filename, reference_pdf,
        ) if pro else (
            converter_url, converter_token, content, x_filename
        )
        conversion_result = await asyncio.to_thread(converter_call, *converter_args)
        if pro:
            output, viewer_html, report = conversion_result
        else:
            output, report = conversion_result
            viewer_html = None
    except HTTPError as exc:
        if exc.code == 409:
            raise HTTPException(
                status_code=409,
                detail="La escala del DXF requiere confirmación explícita desde el preanálisis.",
            ) from exc
        if exc.code == 422:
            raise HTTPException(status_code=422, detail="El DXF no pudo convertirse a IFC.") from exc
        logger.warning("DXF-to-IFC converter returned HTTP %s", exc.code)
        raise HTTPException(status_code=502, detail="El servicio de conversión DXF→IFC devolvió un error.") from exc
    except (TimeoutError, URLError) as exc:
        logger.warning("DXF-to-IFC converter unavailable: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="No fue posible completar la conversión DXF→IFC.") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        logger.warning("DXF-to-IFC converter returned an invalid response: %s", exc)
        raise HTTPException(status_code=502, detail="El conversor devolvió un IFC no válido.") from exc

    try:
        output_text = output.decode("utf-8")
        from backend.app.modules.digital_twin.domain.ifc_ingestion import parse_ifc_step

        # Analizar un IFC grande es trabajo de CPU: fuera del event loop para
        # que el resto del sistema siga respondiendo.
        parsed = await asyncio.to_thread(parse_ifc_step, output_text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="El IFC generado no pasó la validación.") from exc

    required = {"IFCPROJECT", "IFCSITE", "IFCBUILDING", "IFCBUILDINGSTOREY"}
    missing = sorted(required - set(parsed["entity_types"]))
    if missing:
        raise HTTPException(status_code=502, detail=f"El IFC generado no contiene: {', '.join(missing)}.")

    output_sha256 = hashlib.sha256(output).hexdigest()
    stem = _safe_stem(x_filename)
    output_filename = f"{stem}.ifc"
    version = _model_version(
        source_sha256, pro, unit_override, roof_configuration, unit_selection_mode,
        reference_pdf_sha256,
    )
    model_key = f"{stem}-dxf-ifc"
    now = datetime.now(timezone.utc)
    model_version_id = (
        await session.execute(
            text(
                """
                INSERT INTO twin_model_versions(
                    tenant_id, model_key, version, source_system, source_format,
                    lifecycle_status, schema_uri, source_revision, document_ref,
                    content_sha256, metadata
                )
                VALUES(
                    :tenant, :key, :version, 'DXF_TO_IFC', 'IFC4',
                    'DRAFT', 'https://standards.buildingsmart.org/IFC/RELEASE/IFC4/ADD2_TC1/',
                    :revision, :document_ref, :sha, CAST(:metadata AS jsonb)
                )
                RETURNING id
                """
            ),
            {
                "tenant": tenant,
                "key": model_key,
                "version": version,
                "revision": source_sha256[:16],
                "document_ref": x_filename,
                "sha": output_sha256,
                "metadata": json.dumps(
                    {
                        "conversion": "DXF_TO_IFC",
                        "source_filename": x_filename,
                        "source_sha256": source_sha256,
                        "report": report,
                    }
                ),
            },
        )
    ).scalar_one()

    await session.execute(
        text(
            """
            INSERT INTO twin_model_files(
                tenant_id, model_version_id, filename, media_type,
                size_bytes, content_sha256, content
            )
            VALUES(:tenant, :model_version, :filename, 'application/x-step',
                   :size, :sha, :content)
            """
        ),
        {
            "tenant": tenant,
            "model_version": model_version_id,
            "filename": output_filename,
            "size": len(output),
            "sha": output_sha256,
            "content": output,
        },
    )
    document_id = (
        await session.execute(
            text(
                """
                INSERT INTO twin_cde_documents(
                    tenant_id, model_version_id, document_key, filename,
                    media_type, content_sha256, file_size_bytes,
                    lifecycle_state, revision, discipline, originator, metadata
                )
                VALUES(
                    :tenant, :model_version, :key, :filename,
                    'application/x-step', :sha, :size,
                    'WIP', 'DRAFT-1', 'BIM', 'DXF_TO_IFC', CAST(:metadata AS jsonb)
                )
                RETURNING id
                """
            ),
            {
                "tenant": tenant,
                "model_version": model_version_id,
                "key": f"{model_key}:{version}",
                "filename": output_filename,
                "sha": output_sha256,
                "size": len(output),
                "metadata": json.dumps({"source_sha256": source_sha256, "report": report}),
            },
        )
    ).scalar_one()

    entities = parsed["entities_dict"]
    entity_by_express = {entity["express_id"]: entity for entity in entities}
    relation_types = {
        "IFCRELAGGREGATES",
        "IFCRELCONTAINEDINSPATIALSTRUCTURE",
        "IFCRELDEFINESBYPROPERTIES",
        "IFCRELASSOCIATESCLASSIFICATION",
    }
    node_rows = []
    entity_rows = []
    entity_node_ids = {}
    for entity in entities:
        node_id = None
        if entity["global_id"] and entity["entity_type"] not in relation_types:
            node_id = uuid4()
            entity_node_ids[entity["express_id"]] = node_id
            node_rows.append(
                {
                    "id": str(node_id),
                    "node_type": entity["entity_type"].lower(),
                    "code": f"IFC:{entity['global_id']}",
                    "name": entity["name"] or entity["global_id"],
                    "metadata": {
                        "ifc_global_id": entity["global_id"],
                        "model_version_id": str(model_version_id),
                        "conversion": "BIM_PRO" if pro else "DXF_TO_IFC",
                    },
                }
            )
        entity_rows.append(
            {
                "express_id": entity["express_id"],
                "entity_type": entity["entity_type"],
                "global_id": entity["global_id"],
                "name": entity["name"],
                "object_type": entity["object_type"],
                "attributes": list(parsed["by_id"][entity["express_id"]].args),
                "properties": entity["properties"],
                "node_id": str(node_id) if node_id else None,
            }
        )

    if node_rows:
        await session.execute(
            text(
                """
                INSERT INTO twin_nodes(
                    id, tenant_id, node_type, code, name, status, metadata
                )
                SELECT x.id::uuid, :tenant, x.node_type, x.code, x.name,
                       'unknown', x.metadata::jsonb
                FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
                    id text, node_type text, code text, name text, metadata jsonb
                )
                ON CONFLICT (tenant_id, code) DO NOTHING
                """
            ),
            {"tenant": tenant, "rows": json.dumps(node_rows)},
        )
        node_codes = [row["code"] for row in node_rows]
        node_mapping_rows = (
            await session.execute(
                text(
                    """
                    SELECT id, code FROM twin_nodes
                    WHERE tenant_id=:tenant
                      AND code IN (
                          SELECT value FROM jsonb_array_elements_text(CAST(:codes AS jsonb))
                      )
                    """
                ),
                {"tenant": tenant, "codes": json.dumps(node_codes)},
            )
        ).mappings().all()
        id_to_node = _map_express_to_node(
            entity_node_ids, entity_by_express, node_mapping_rows,
        )
        binding_rows = [
            {
                "node_id": str(id_to_node[express_id]),
                "identifier": entity_by_express[express_id]["global_id"],
                "entity_type": entity_by_express[express_id]["entity_type"],
            }
            for express_id in id_to_node
        ]
        await session.execute(
            text(
                """
                INSERT INTO twin_bindings(
                    tenant_id, node_id, model_version_id, identifier_system,
                    identifier_type, identifier, confidence, metadata
                )
                SELECT :tenant, x.node_id::uuid, :model_version, 'IFC', 'GUID',
                       x.identifier, 1.0, jsonb_build_object('ifc_entity', x.entity_type)
                FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
                    node_id text, identifier text, entity_type text
                )
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "tenant": tenant,
                "model_version": model_version_id,
                "rows": json.dumps(binding_rows),
            },
        )
    else:
        id_to_node = {}

    for row in entity_rows:
        if row["node_id"] and row["express_id"] in id_to_node:
            row["node_id"] = str(id_to_node[row["express_id"]])

    await _insert_ifc_entities_in_batches(
        session, tenant, model_version_id, entity_rows,
    )

    relation_rows = [
        {
            "relation_id": relation[0],
            "relation_type": relation[1],
            "from_id": relation[2],
            "to_id": relation[3],
        }
        for relation in parsed["relations"]
    ]
    if relation_rows:
        await session.execute(
            text(
                """
                INSERT INTO twin_ifc_relations(
                    tenant_id, model_version_id, express_id, relation_type,
                    from_express_id, to_express_id, metadata
                )
                SELECT :tenant, :model_version, x.relation_id, x.relation_type,
                       x.from_id, x.to_id, '{}'::jsonb
                FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
                    relation_id int, relation_type text, from_id int, to_id int
                )
                ON CONFLICT DO NOTHING
                """
            ),
            {
                "tenant": tenant,
                "model_version": model_version_id,
                "rows": json.dumps(relation_rows),
            },
        )
        edge_rows = [
            {
                "from_node": str(id_to_node[relation[2]]),
                "to_node": str(id_to_node[relation[3]]),
                "relation": f"IFC_{relation[1]}",
            }
            for relation in parsed["relations"]
            if relation[1] in {"aggregates", "contains"}
            and relation[2] in id_to_node
            and relation[3] in id_to_node
        ]
        if edge_rows:
            await session.execute(
                text(
                    """
                    INSERT INTO twin_edges(
                        tenant_id, from_node, to_node, relation, metadata
                    )
                    SELECT :tenant, x.from_node::uuid, x.to_node::uuid,
                           x.relation, jsonb_build_object(
                               'model_version_id', CAST(:model_version AS text)
                           )
                    FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(
                        from_node text, to_node text, relation text
                    )
                    ON CONFLICT DO NOTHING
                    """
                ),
                {
                    "tenant": tenant,
                    "model_version": str(model_version_id),
                    "rows": json.dumps(edge_rows),
                },
            )

    await session.execute(
        text(
            """
            UPDATE twin_bim_conversions
            SET active_publication=false,
                publication_lock_version=publication_lock_version+1
            WHERE tenant_id=:tenant
              AND model_version_id=:model_version
              AND active_publication=true
            """
        ),
        {
            "tenant": tenant,
            "model_version": model_version_id,
        },
    )
    conversion_id = (
        await session.execute(
            text(
                """
                INSERT INTO twin_bim_conversions(
                    tenant_id, model_version_id, source_filename, source_media_type,
                    source_sha256, source_size_bytes, output_filename, output_sha256,
                    output_size_bytes, converter_engine, status, quality_status,
                    confidence, source_entity_count, converted_entity_count, report,
                    viewer_html
                )
                VALUES(
                    :tenant, :model_version, :source_filename, 'application/dxf',
                    :source_sha256, :source_size, :output_filename, :output_sha256,
                    :output_size,                     :engine,
                    :status, :quality, :confidence, :source_count, :converted_count,
                    CAST(:report AS jsonb), :viewer_html
                )
                RETURNING id
                """
            ),
            {
                "tenant": tenant,
                "model_version": model_version_id,
                "source_filename": x_filename,
                "source_sha256": source_sha256,
                "source_size": len(content),
                "output_filename": output_filename,
                "output_sha256": output_sha256,
                "output_size": len(output),
                "engine": converter_engine,
                "status": report.get("status", "DRAFT"),
                "quality": report.get("quality", "REVIEW_REQUIRED"),
                "confidence": 0.55,
                "source_count": int(report.get("source_entity_count", 0)),
                "converted_count": int(report.get("converted_entity_count", 0)),
                "report": json.dumps(report),
                "viewer_html": viewer_html,
            },
        )
    ).scalar_one()
    await session.commit()
    return {
        "conversion_id": str(conversion_id),
        "model_version_id": str(model_version_id),
        "cde_document_id": str(document_id),
        "filename": output_filename,
        "sha256": output_sha256,
        "size_bytes": len(output),
        "entity_count": parsed["entity_count"],
        "report": report,
        "viewer_url": f"/api/v1/digital-twin/bim/conversions/{conversion_id}/viewer" if viewer_html else None,
        "idempotent": False,
        "created_at": now.isoformat(),
    }


@router.put("/conversions/{conversion_id}/cad-analysis")
async def attach_cad_agent_analysis(
    conversion_id: UUID,
    request: Request,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_CAD_AGENT_ANALYSIS_BYTES:
            raise HTTPException(status_code=413, detail="Los informes de agentes superan el límite permitido.")
    if not body:
        raise HTTPException(status_code=400, detail="Faltan los informes de agentes CAD.")
    try:
        analysis_payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Los informes de agentes no contienen JSON válido.") from exc

    verified_analysis = None
    if isinstance(analysis_payload, dict):
        token = os.getenv("CAD_AGENT_TOKEN", "")
        signature = analysis_payload.get("integrity_signature")
        if "integrity_payload" in analysis_payload:
            verified_analysis = verify_agent_analysis_envelope(
                analysis_payload.get("integrity_payload"),
                token,
                auth.tenant_id,
                signature,
            )
        else:
            legacy_analysis = dict(analysis_payload)
            legacy_signature = legacy_analysis.pop("integrity_signature", None)
            if verify_agent_analysis_signature(
                legacy_analysis, token, auth.tenant_id, legacy_signature,
            ):
                verified_analysis = legacy_analysis
    if verified_analysis is None:
        raise HTTPException(status_code=403, detail="La firma de los informes de agentes no es válida.")

    tenant = UUID(auth.tenant_id)
    conversion = (
        await session.execute(
            text(
                """
                SELECT source_sha256, model_version_id, report
                FROM twin_bim_conversions
                WHERE tenant_id=:tenant AND id=:conversion_id
                FOR UPDATE
                """
            ),
            {"tenant": tenant, "conversion_id": conversion_id},
        )
    ).mappings().first()
    if conversion is None:
        raise HTTPException(status_code=404, detail="Conversión BIM no encontrada.")

    analysis = _validate_cad_agent_analysis(verified_analysis, conversion["source_sha256"])
    report = dict(conversion["report"] or {})
    report["cad_agent_analysis"] = analysis
    serialized_report = json.dumps(report, ensure_ascii=False)
    await session.execute(
        text(
            """
            UPDATE twin_bim_conversions
            SET report=CAST(:report AS jsonb)
            WHERE tenant_id=:tenant AND id=:conversion_id
            """
        ),
        {"tenant": tenant, "conversion_id": conversion_id, "report": serialized_report},
    )
    if conversion["model_version_id"] is not None:
        await session.execute(
            text(
                """
                UPDATE twin_model_versions
                SET metadata=jsonb_set(
                    COALESCE(metadata, '{}'::jsonb), '{report}',
                    CAST(:report AS jsonb), true
                )
                WHERE tenant_id=:tenant AND id=:model_version_id
                """
            ),
            {
                "tenant": tenant,
                "model_version_id": conversion["model_version_id"],
                "report": serialized_report,
            },
        )
        await session.execute(
            text(
                """
                UPDATE twin_cde_documents
                SET metadata=jsonb_set(
                    COALESCE(metadata, '{}'::jsonb), '{report}',
                    CAST(:report AS jsonb), true
                )
                WHERE tenant_id=:tenant AND model_version_id=:model_version_id
                """
            ),
            {
                "tenant": tenant,
                "model_version_id": conversion["model_version_id"],
                "report": serialized_report,
            },
        )
    await session.commit()
    return {"conversion_id": str(conversion_id), "report": report}


@router.get("/conversions/{conversion_id}/viewer")
async def get_bim_pro_viewer(
    conversion_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    row = (
        await session.execute(
            text(
                """
                SELECT viewer_html, output_filename
                FROM twin_bim_conversions
                WHERE tenant_id=:tenant AND id=:conversion_id
                  AND viewer_html IS NOT NULL
                """
            ),
            {"tenant": UUID(auth.tenant_id), "conversion_id": conversion_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Visor BIM Pro no encontrado.")
    return Response(
        content=bytes(row["viewer_html"]),
        media_type="text/html",
        headers={
            "Content-Disposition": f'inline; filename="{_safe_stem(row["output_filename"])}-viewer.html"',
            "Cache-Control": "private, max-age=300",
        },
    )


@router.get("/models/{model_version_id}/viewer")
async def download_latest_bim_pro_viewer(
    model_version_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    row = (
        await session.execute(
            text(
                """
                SELECT c.viewer_html, c.output_filename
                  FROM twin_bim_conversions c
                 WHERE c.tenant_id=:tenant
                   AND c.model_version_id=:model_version_id
                   AND c.viewer_html IS NOT NULL
                 ORDER BY c.created_at DESC, c.id DESC
                 LIMIT 1
                """
            ),
            {
                "tenant": UUID(auth.tenant_id),
                "model_version_id": model_version_id,
            },
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=404,
            detail="El modelo seleccionado no tiene un visor BIM Pro guardado.",
        )
    return Response(
        content=bytes(row["viewer_html"]),
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_safe_stem(row["output_filename"])}-viewer.html"'
            ),
            "Cache-Control": "private, max-age=300",
        },
    )
