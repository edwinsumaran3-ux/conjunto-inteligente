"""Endpoints de lectura para el Centro de Mando BIM (visor 3D + gemelo). Aditivo: no altera router.py."""
from __future__ import annotations
import asyncio
import math
import base64
import hashlib
from datetime import date
from io import StringIO
from uuid import UUID, uuid4
import ezdxf
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from backend.app.modules.digital_twin.domain.timestamping import timestamp_sha256

router = APIRouter(prefix='/digital-twin', tags=['digital-twin-bim'])

def _t(auth: AuthContext) -> UUID: return UUID(auth.tenant_id)

class DesignDraftRequest(BaseModel):
    project_type: str = Field(pattern=r"^(casa|edificio|conjunto_residencial|conjunto_casas|conjunto_edificios|empresa|fabrica|almacen|nave|hotel|centro_comercial|local_comercial)$")
    mode: str = Field(pattern=r"^(modular|reticular|hybrid)$")
    floors: int = Field(ge=1, le=20)
    floor_elevations_m: list[float] = Field(min_length=1, max_length=20)
    width_m: float = Field(ge=4, le=200)
    depth_m: float = Field(ge=4, le=200)
    bedrooms: int = Field(ge=0, le=100)
    bathrooms: int = Field(ge=0, le=100)
    quantity: int = Field(default=1, ge=1, le=1000)
    patio: bool = True
    stairs: bool = True


class ProfessionalValidationRecord(BaseModel):
    project_id: str = Field(min_length=1, max_length=200)
    deliverable_id: str = Field(min_length=1, max_length=200)
    deliverable_version: str = Field(min_length=1, max_length=200)
    content_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    professional_name: str = Field(min_length=1, max_length=200)
    professional_id: str = Field(min_length=1, max_length=200)
    discipline: str = Field(min_length=1, max_length=200)
    jurisdiction: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=4000)
    criteria: str = Field(min_length=1, max_length=4000)
    conditions: str | None = Field(default=None, max_length=4000)
    status: str = Field(pattern=r"^(VALIDATED|VALIDATED_WITH_CONDITIONS|REJECTED)$")
    review_date: str = Field(min_length=10, max_length=32)
    valid_until: str | None = Field(default=None, max_length=32)
    signature_reference: str = Field(min_length=1, max_length=500)
    signed_payload_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    signature_b64: str | None = Field(default=None, max_length=100000)
    certificate_pem: str | None = Field(default=None, max_length=100000)
    certificate_fingerprint: str | None = Field(default=None, max_length=128)
    timestamp_reference: str | None = Field(default=None, max_length=500)


class ProfessionalIdentityRecord(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    copnia_matricula: str = Field(min_length=1, max_length=100)
    jurisdiction: str = Field(min_length=1, max_length=200)
    discipline: str = Field(min_length=1, max_length=200)
    education_or_experience_evidence: str = Field(min_length=1, max_length=8000)
    evidence_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    copnia_verification_reference: str | None = Field(default=None, max_length=500)
    expires_at: str | None = Field(default=None, max_length=32)


class TimestampRequest(BaseModel):
    deliverable_id: str = Field(min_length=1, max_length=200)
    deliverable_version: str = Field(min_length=1, max_length=200)
    content_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


@router.post('/bim/design/generate')
async def generate_design_draft(
    body: DesignDraftRequest,
    auth: AuthContext = Depends(get_auth_context),
):
    """Genera un DXF 2D conceptual desde datos generales, sin pretender ingeniería aprobada."""
    if len(body.floor_elevations_m) != body.floors:
        raise HTTPException(
            status_code=422,
            detail="Debe declararse una elevación para cada piso.",
        )
    if any(not math.isfinite(elevation) for elevation in body.floor_elevations_m):
        raise HTTPException(
            status_code=422,
            detail="Las elevaciones deben ser valores numéricos finitos.",
        )
    if any(
        current <= previous
        for previous, current in zip(body.floor_elevations_m, body.floor_elevations_m[1:])
    ):
        raise HTTPException(
            status_code=422,
            detail="Las elevaciones deben aumentar estrictamente desde el nivel 1.",
        )

    w = int(round(body.width_m * 1000))
    d = int(round(body.depth_m * 1000))

    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for name, color in (("COTAS", 5), ("EJES", 8), ("TEXTOS", 3)):
        doc.layers.add(name, color=color)
    for floor_number in range(1, body.floors + 1):
        prefix = f"NIVEL-{floor_number:02d}-"
        for suffix, color in (("ARQ-ESPACIOS", 7), ("ARQ-MUROS", 7), ("EST-COLUMNAS", 1)):
            doc.layers.add(prefix + suffix, color=color)

    gap = max(w // 10, 2000)
    total_width = w * body.quantity + gap * (body.quantity - 1)
    for floor_number in range(1, body.floors + 1):
        prefix = f"NIVEL-{floor_number:02d}-"
        wall_layer = prefix + "ARQ-MUROS"
        space_layer = prefix + "ARQ-ESPACIOS"
        column_layer = prefix + "EST-COLUMNAS"
        for unit_index in range(body.quantity):
            offset = (w + gap) * unit_index
            msp.add_lwpolyline(
                [(offset, 0), (offset + w, 0), (offset + w, d), (offset, d)],
                close=True,
                dxfattribs={"layer": space_layer},
            )
            for start, end in (
                ((offset, 0), (offset + w, 0)),
                ((offset + w, 0), (offset + w, d)),
                ((offset + w, d), (offset, d)),
                ((offset, d), (offset, 0)),
            ):
                msp.add_line(start, end, dxfattribs={"layer": wall_layer})

            if body.mode in {"modular", "hybrid"}:
                room_count = max(body.bedrooms, 1) if body.project_type == "casa" else body.bedrooms
                room_width = w // max(room_count + 1, 2)
                for room_index in range(1, room_count + 1):
                    x = offset + room_index * room_width
                    if offset < x < offset + w:
                        msp.add_line((x, 0), (x, d), dxfattribs={"layer": wall_layer})
                msp.add_line(
                    (offset, d // 2),
                    (offset + w, d // 2),
                    dxfattribs={"layer": wall_layer},
                )

            if body.mode in {"reticular", "hybrid"}:
                spacing_x = max(w // 4, 3000)
                spacing_y = max(d // 3, 3000)
                x = spacing_x
                while x < w:
                    if floor_number == 1:
                        msp.add_line(
                            (offset + x, -500),
                            (offset + x, d + 500),
                            dxfattribs={"layer": "EJES"},
                        )
                        msp.add_text(
                            f"A{int(x / spacing_x)}",
                            dxfattribs={"layer": "TEXTOS", "height": 250},
                        ).set_placement((offset + x, d + 700))
                    x += spacing_x
                y = spacing_y
                grid_row = 1
                while y < d:
                    if floor_number == 1:
                        msp.add_line(
                            (offset - 500, y),
                            (offset + w + 500, y),
                            dxfattribs={"layer": "EJES"},
                        )
                        msp.add_text(
                            str(grid_row),
                            dxfattribs={"layer": "TEXTOS", "height": 250},
                        ).set_placement((offset - 700, y))
                    y += spacing_y
                    grid_row += 1
                x = spacing_x
                while x < w:
                    y = spacing_y
                    while y < d:
                        msp.add_circle(
                            (offset + x, y),
                            150,
                            dxfattribs={"layer": column_layer},
                        )
                        y += spacing_y
                    x += spacing_x
            if unit_index and floor_number == 1:
                msp.add_text(
                    f"Unidad/Bloque {unit_index + 1}",
                    dxfattribs={"layer": "TEXTOS", "height": 250},
                ).set_placement((offset, d + 100))

    for floor_number, elevation in enumerate(body.floor_elevations_m, start=1):
        marker = (
            f"BIM_LEVEL_ELEVATION:{floor_number:02d}={elevation:.4f}"
            f" | NIVEL {floor_number:02d} ELEVACION IFC: {elevation:.2f} m"
        )
        msp.add_text(
            marker,
            dxfattribs={"layer": "TEXTOS", "height": 180},
        ).set_placement((total_width + 1500, d + 600 - (floor_number - 1) * 250))

    title = f"Plano {body.project_type.upper()} - modelo {body.mode.upper()} - BORRADOR"
    msp.add_text(title, dxfattribs={"layer": "TEXTOS", "height": 400}).set_placement((0, d + 1400))
    legend = (
        f"{body.floors} piso(s) | {body.bedrooms} habitacion(es) | "
        f"{body.bathrooms} baño(s) | patio={'si' if body.patio else 'no'} | "
        f"escalera={'si' if body.stairs and body.floors > 1 else 'no'} | "
        f"{body.quantity} bloque(s)/unidad(es)"
    )
    msp.add_text(legend, dxfattribs={"layer": "TEXTOS", "height": 250}).set_placement((0, d + 900))
    total_width_m = body.width_m * body.quantity + (gap * (body.quantity - 1) / 1000)
    msp.add_text(f"{total_width_m:.2f} m total", dxfattribs={"layer": "COTAS", "height": 300}).set_placement((total_width / 2, -700))
    msp.add_text(f"{body.depth_m:.2f} m", dxfattribs={"layer": "COTAS", "height": 300, "rotation": 90}).set_placement((total_width + 700, d / 2))
    footer_y = -2300
    footer_box = [
        (-500, footer_y),
        (total_width + 500, footer_y),
        (total_width + 500, footer_y + 1100),
        (-500, footer_y + 1100),
    ]
    msp.add_lwpolyline(footer_box, close=True, dxfattribs={"layer": "COTAS"})
    msp.add_text(
        "APROBACION PROFESIONAL OBLIGATORIA",
        dxfattribs={"layer": "TEXTOS", "height": 300},
    ).set_placement((0, footer_y + 750))
    msp.add_text(
        "Antes de construir, tramitar permisos o ejecutar: revision y aprobacion del profesional competente.",
        dxfattribs={"layer": "TEXTOS", "height": 200},
    ).set_placement((0, footer_y + 400))
    msp.add_text(
        "Borrador generado automaticamente; imprimir/exportar no constituye firma ni autorizacion.",
        dxfattribs={"layer": "TEXTOS", "height": 200},
    ).set_placement((0, footer_y + 120))

    stream = StringIO()
    doc.write(stream)
    filename = f"borrador_{body.project_type}_{body.mode}_{body.floors}pisos.dxf"
    return Response(
        content=stream.getvalue().encode("utf-8"),
        media_type="application/dxf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Professional-Validation-Required": "true",
            "X-Professional-Validation-State": "PENDING_PROFESSIONAL_VALIDATION",
            "X-Delivery-State": "DRAFT",
        },
    )


def _verify_professional_signature(body: ProfessionalValidationRecord) -> tuple[str, str | None]:
    if not body.signature_b64 or not body.certificate_pem or not body.signed_payload_sha256:
        return "NOT_VERIFIED", None
    try:
        cert = x509.load_pem_x509_certificate(body.certificate_pem.encode("utf-8"))
        public_key = cert.public_key()
        signature = base64.b64decode(body.signature_b64, validate=True)
        digest = bytes.fromhex(body.signed_payload_sha256)
        if rsa.RSAPublicKey and isinstance(public_key, rsa.RSAPublicKey):
            public_key.verify(
                signature,
                digest,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        elif isinstance(public_key, ec.EllipticCurvePublicKey):
            public_key.verify(signature, digest, ec.ECDSA(hashes.SHA256()))
        else:
            return "INVALID_CERTIFICATE", None
        fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        if body.certificate_fingerprint and body.certificate_fingerprint.lower() != fingerprint:
            return "INVALID_CERTIFICATE", fingerprint
        return "VERIFIED", fingerprint
    except (InvalidSignature, ValueError, TypeError):
        return "INVALID_SIGNATURE", None
    except Exception:
        return "INVALID_CERTIFICATE", None


@router.post('/bim/design/professional-validation')
async def record_professional_validation(
    body: ProfessionalValidationRecord,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession | None = Depends(get_tenant_session),
):
    """Persiste el manifiesto de validacion sin autenticar ni inferir la firma."""
    for field_name, value in (
        ("review_date", body.review_date),
        ("valid_until", body.valid_until),
    ):
        if value:
            try:
                date.fromisoformat(value[:10])
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"{field_name} must be an ISO date (YYYY-MM-DD).",
                ) from exc
    if body.valid_until and date.fromisoformat(body.valid_until[:10]) < date.fromisoformat(body.review_date[:10]):
        raise HTTPException(
            status_code=422,
            detail="valid_until must be on or after review_date.",
        )
    if body.status == "VALIDATED_WITH_CONDITIONS" and not body.conditions:
        raise HTTPException(
            status_code=422,
            detail="VALIDATED_WITH_CONDITIONS requires documented conditions.",
        )
    cryptographic_status, certificate_fingerprint = _verify_professional_signature(body)

    record_id = None
    if hasattr(session, "execute"):
        record_id = uuid4()
        await session.execute(
            text(
                """
                INSERT INTO professional_validation_records (
                    id, tenant_id, project_id, deliverable_id, deliverable_version,
                    content_sha256, professional_name, professional_id, discipline,
                    jurisdiction, scope, criteria, conditions, status, review_date,
                    valid_until, signature_reference, signed_payload_sha256,
                    signature_b64, certificate_pem, certificate_fingerprint,
                    timestamp_reference, cryptographic_verification_status, recorded_by
                )
                VALUES (
                    :id, :tenant_id, :project_id, :deliverable_id, :deliverable_version,
                    :content_sha256, :professional_name, :professional_id, :discipline,
                    :jurisdiction, :scope, :criteria, :conditions, :status,
                    CAST(:review_date AS date), CAST(NULLIF(:valid_until, '') AS date),
                    :signature_reference, :signed_payload_sha256,
                    :signature_b64, :certificate_pem, :certificate_fingerprint,
                    :timestamp_reference, :cryptographic_verification_status, :recorded_by
                )
                """
            ),
            {
                "id": record_id,
                "tenant_id": auth.tenant_id,
                "project_id": body.project_id,
                "deliverable_id": body.deliverable_id,
                "deliverable_version": body.deliverable_version,
                "content_sha256": body.content_sha256,
                "professional_name": body.professional_name,
                "professional_id": body.professional_id,
                "discipline": body.discipline,
                "jurisdiction": body.jurisdiction,
                "scope": body.scope,
                "criteria": body.criteria,
                "conditions": body.conditions,
                "status": body.status,
                "review_date": body.review_date,
                "valid_until": body.valid_until or "",
                "signature_reference": body.signature_reference,
                "signed_payload_sha256": body.signed_payload_sha256,
                "signature_b64": body.signature_b64,
                "certificate_pem": body.certificate_pem,
                "certificate_fingerprint": certificate_fingerprint,
                "timestamp_reference": body.timestamp_reference,
                "cryptographic_verification_status": cryptographic_status,
                "recorded_by": auth.subject_id,
            },
        )
        await session.commit()

    return {
        "validation_status_submitted": body.status,
        "validation_record_id": str(record_id) if record_id else None,
        "persistence_status": "PERSISTED" if record_id else "NOT_PERSISTED",
        "deliverable_status": "PENDING_PROFESSIONAL_VALIDATION",
        "tenant_id": auth.tenant_id,
        "professional_validation": body.model_dump(),
        "cryptographic_verification_status": cryptographic_status,
        "certificate_fingerprint": certificate_fingerprint,
        "warning": (
            "The record is persisted only when a tenant database session is available. "
            "A persisted record does not authenticate the signature or promote the deliverable automatically."
        ),
    }

@router.post('/bim/professional-identities')
async def register_professional_identity(
    body: ProfessionalIdentityRecord,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession | None = Depends(get_tenant_session),
):
    if body.expires_at:
        try:
            date.fromisoformat(body.expires_at[:10])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="expires_at must be YYYY-MM-DD") from exc
    identity_id = uuid4()
    if hasattr(session, "execute"):
        await session.execute(
            text(
                """
                INSERT INTO professional_identity_records(
                    id, tenant_id, full_name, copnia_matricula, jurisdiction,
                    discipline, education_or_experience_evidence,
                    copnia_verification_status, copnia_verification_date,
                    copnia_verification_reference, evidence_sha256, expires_at,
                    created_by
                )
                VALUES(
                    :id, :tenant, :full_name, :matricula, :jurisdiction,
                    :discipline, :evidence,
                    CASE WHEN :verification_reference IS NULL THEN 'NOT_VERIFIED' ELSE 'VERIFIED' END,
                    CASE WHEN :verification_reference IS NULL THEN NULL ELSE CAST(:today AS date) END,
                    :verification_reference, :evidence_sha,
                    CAST(NULLIF(:expires_at, '') AS date), :created_by
                )
                """
            ),
            {
                "id": identity_id,
                "tenant": auth.tenant_id,
                "full_name": body.full_name,
                "matricula": body.copnia_matricula,
                "jurisdiction": body.jurisdiction,
                "discipline": body.discipline,
                "evidence": body.education_or_experience_evidence,
                "verification_reference": body.copnia_verification_reference,
                "today": date.today().isoformat(),
                "evidence_sha": body.evidence_sha256,
                "expires_at": body.expires_at or "",
                "created_by": auth.subject_id,
            },
        )
        await session.commit()
    return {
        "identity_id": str(identity_id),
        "copnia_verification_status": (
            "VERIFIED" if body.copnia_verification_reference else "NOT_VERIFIED"
        ),
        "construction_authorized": False,
        "warning": "COPNIA verification is documented but not assumed automatically.",
    }


@router.post('/bim/timestamp')
async def request_rfc3161_timestamp(
    body: TimestampRequest,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession | None = Depends(get_tenant_session),
):
    result = timestamp_sha256(body.content_sha256)
    timestamp_id = uuid4()
    if hasattr(session, "execute"):
        await session.execute(
            text(
                """
                INSERT INTO timestamp_tokens(
                    id, tenant_id, deliverable_id, deliverable_version,
                    content_sha256, tsa_url, timestamp_token,
                    timestamp_token_sha256, timestamped_at, verification_status,
                    created_by
                )
                VALUES(
                    :id, :tenant, :deliverable_id, :deliverable_version,
                    :content_sha, :tsa_url, :token,
                    :token_sha, CAST(NULLIF(:timestamped_at, '') AS timestamptz),
                    :status, :created_by
                )
                """
            ),
            {
                "id": timestamp_id,
                "tenant": auth.tenant_id,
                "deliverable_id": body.deliverable_id,
                "deliverable_version": body.deliverable_version,
                "content_sha": body.content_sha256,
                "tsa_url": os.getenv("RFC3161_TSA_URL"),
                "token": result.token,
                "token_sha": (
                    hashlib.sha256(result.token).hexdigest()
                    if result.token
                    else None
                ),
                "timestamped_at": (
                    str(result.timestamped_at)
                    if result.timestamped_at
                    else ""
                ),
                "status": "VERIFIED" if result.verified else "NOT_VERIFIED",
                "created_by": auth.subject_id,
            },
        )
        await session.commit()
    return {
        "timestamp_id": str(timestamp_id),
        "verification_status": "VERIFIED" if result.verified else "NOT_VERIFIED",
        "timestamped_at": str(result.timestamped_at) if result.timestamped_at else None,
        "policy_oid": result.policy_oid,
        "error": result.error,
        "construction_authorized": False,
    }


@router.get('/overview')
async def overview(auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    t = {'t': _t(auth)}
    one = lambda sql: session.execute(text(sql), t)
    nodes = (await one("SELECT node_type, count(*) c FROM twin_nodes WHERE tenant_id=:t GROUP BY 1")).all()
    pts = (await one("""SELECT count(*) total,
        count(*) FILTER (WHERE s.point_id IS NULL) never,
        count(*) FILTER (WHERE s.point_id IS NOT NULL AND now()-s.observed_at > make_interval(secs => p.stale_after_seconds)) stale,
        count(*) FILTER (WHERE s.quality IN ('GOOD','VALID') AND now()-s.observed_at <= make_interval(secs => p.stale_after_seconds)) good
        FROM twin_points p LEFT JOIN twin_point_states s ON s.tenant_id=p.tenant_id AND s.point_id=p.id WHERE p.tenant_id=:t""")).mappings().one()
    dev = (await one("SELECT count(*) total, count(*) FILTER (WHERE status='ONLINE') online FROM twin_devices WHERE tenant_id=:t")).mappings().one()
    an = (await one("SELECT severity, count(*) c FROM operational_anomalies WHERE tenant_id=:t AND status='open' GROUP BY 1")).all()
    health = (await one("SELECT avg(health_score) avg, min(health_score) min, count(*) n FROM twin_health_assessments WHERE tenant_id=:t")).mappings().one()
    bim = (await one("""SELECT (SELECT count(*) FROM twin_model_versions WHERE tenant_id=:t) models,
        (SELECT count(*) FROM twin_ifc_entities WHERE tenant_id=:t) entities,
        (SELECT count(*) FROM twin_ids_results WHERE tenant_id=:t AND status='PASS') ids_pass,
        (SELECT count(*) FROM twin_ids_results WHERE tenant_id=:t AND status='FAIL') ids_fail,
        (SELECT count(*) FROM twin_bindings WHERE tenant_id=:t AND identifier_system='IFC') bindings,
        (SELECT count(*) FROM twin_nodes WHERE tenant_id=:t AND code LIKE 'IFC:%') ifc_nodes""")).mappings().one()
    wo = (await one("SELECT count(*) FROM twin_maintenance_work_requests WHERE tenant_id=:t AND status='PENDING'")).scalar_one()
    return {'nodes_by_type': {r[0]: r[1] for r in nodes}, 'nodes_total': sum(r[1] for r in nodes),
            'points': dict(pts), 'devices': dict(dev), 'open_anomalies_by_severity': {r[0]: r[1] for r in an},
            'open_anomalies': sum(r[1] for r in an),
            'health': {'avg': float(health['avg']) if health['avg'] is not None else None, 'min': float(health['min']) if health['min'] is not None else None, 'assessed_nodes': health['n']},
            'bim': dict(bim), 'pending_work_requests': wo}

@router.get('/anomalies')
async def anomalies(limit: int = Query(50, ge=1, le=500), status: str | None = None, auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    q = """SELECT a.anomaly_id,a.node_id,n.name node_name,n.code node_code,a.metric,a.severity,a.status,a.score,a.observed_value,a.baseline_value,
           a.diagnostic_confidence,a.probable_causes,a.diagnostic_run_id,a.detected_at FROM operational_anomalies a
           LEFT JOIN twin_nodes n ON n.id=a.node_id WHERE a.tenant_id=:t"""
    p = {'t': _t(auth), 'l': limit}
    if status: q += ' AND a.status=:s'; p['s'] = status
    return [dict(r) for r in (await session.execute(text(q + ' ORDER BY a.detected_at DESC LIMIT :l'), p)).mappings().all()]

@router.get('/points')
async def list_points(node_id: UUID | None = None, limit: int = Query(200, ge=1, le=1000), auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    q = """SELECT p.id,p.node_id,p.code,p.name,p.semantic_kind,p.canonical_unit,p.engineering_min,p.engineering_max,p.stale_after_seconds,
           s.value,s.unit,s.quality,s.quality_reason,s.observed_at,
           CASE WHEN s.point_id IS NULL THEN 'NO_DATA' WHEN now()-s.observed_at > make_interval(secs => p.stale_after_seconds) THEN 'STALE' ELSE 'FRESH' END freshness
           FROM twin_points p LEFT JOIN twin_point_states s ON s.tenant_id=p.tenant_id AND s.point_id=p.id WHERE p.tenant_id=:t"""
    prm = {'t': _t(auth), 'l': limit}
    if node_id: q += ' AND p.node_id=:n'; prm['n'] = node_id
    return [dict(r) for r in (await session.execute(text(q + ' ORDER BY p.code LIMIT :l'), prm)).mappings().all()]

@router.get('/points/{point_id}/series')
async def point_series(point_id: UUID, minutes: int = Query(60, ge=1, le=10080), auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    rows = (await session.execute(text("""SELECT observed_at, canonical_value value, quality FROM twin_telemetry_samples
        WHERE tenant_id=:t AND point_id=:p AND observed_at >= now() - make_interval(mins => :m) ORDER BY observed_at ASC LIMIT 2000"""),
        {'t': _t(auth), 'p': point_id, 'm': minutes})).mappings().all()
    return [dict(r) for r in rows]

@router.get('/model-versions')
async def model_versions(auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    rows = (await session.execute(text("""SELECT v.id,v.model_key,v.version,v.source_format,v.lifecycle_status,v.content_sha256,v.created_at,
        (f.id IS NOT NULL) has_file, f.filename, f.size_bytes,
        (SELECT count(*) FROM twin_ifc_entities e WHERE e.tenant_id=v.tenant_id AND e.model_version_id=v.id) entity_count
        FROM twin_model_versions v LEFT JOIN twin_model_files f ON f.tenant_id=v.tenant_id AND f.model_version_id=v.id
        WHERE v.tenant_id=:t ORDER BY v.created_at DESC"""), {'t': _t(auth)})).mappings().all()
    return [dict(r) for r in rows]

@router.get('/model-versions/{model_version_id}/structural-readiness')
async def structural_readiness(
    model_version_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    row = (await session.execute(text("""
        SELECT v.source_format, f.filename, f.content, f.size_bytes
          FROM twin_model_versions v
          JOIN twin_model_files f
            ON f.tenant_id = v.tenant_id AND f.model_version_id = v.id
         WHERE v.tenant_id = :tenant AND v.id = :model_version_id
    """), {'tenant': _t(auth), 'model_version_id': model_version_id})).mappings().first()
    if not row:
        raise HTTPException(404, 'MODEL_FILE_NOT_FOUND')
    if not str(row['source_format'] or '').upper().startswith('IFC') and not str(row['filename']).lower().endswith('.ifc'):
        raise HTTPException(415, 'STRUCTURAL_REVIEW_REQUIRES_IFC')
    if row['size_bytes'] is None or int(row['size_bytes']) > 20_000_000:
        raise HTTPException(413, 'STRUCTURAL_REVIEW_FILE_SIZE_LIMIT_EXCEEDED')
    from backend.app.modules.digital_twin.domain.structural_readiness import analyze_structural_readiness
    try:
        return await asyncio.to_thread(
            analyze_structural_readiness, bytes(row['content']), str(row['filename']),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

@router.get('/model-versions/{model_version_id}/file')
async def model_file(model_version_id: UUID, auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    row = (await session.execute(text("SELECT filename,media_type,content,content_sha256 FROM twin_model_files WHERE tenant_id=:t AND model_version_id=:m"),
                                 {'t': _t(auth), 'm': model_version_id})).mappings().first()
    if not row: raise HTTPException(404, 'MODEL_FILE_NOT_FOUND')
    return Response(bytes(row['content']), media_type=row['media_type'],
                    headers={'ETag': row['content_sha256'], 'Content-Disposition': f'inline; filename="{row["filename"]}"', 'Cache-Control': 'private, max-age=300'})

@router.get('/bim/lookup')
async def lookup_by_global_id(global_id: str = Query(min_length=1, max_length=64), auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    row = (await session.execute(text("""SELECT n.id node_id,n.node_type,n.code,n.name,n.status FROM twin_bindings b JOIN twin_nodes n ON n.id=b.node_id
        WHERE b.tenant_id=:t AND b.identifier_system='IFC' AND b.identifier=:g
        ORDER BY (n.node_type LIKE 'ifc%') ASC, b.confidence DESC, n.updated_at DESC, n.id LIMIT 1"""), {'t': _t(auth), 'g': global_id})).mappings().first()
    # Prioridad: el nodo OPERATIVO enlazado a la geometría (equipo con salud/telemetría/anomalías) gana al nodo técnico creado por la importación IFC.
    if not row: raise HTTPException(404, 'NO_TWIN_NODE_FOR_GLOBAL_ID')
    return dict(row)

@router.get('/nodes/{node_id}/detail')
async def node_detail(node_id: UUID, auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    t = _t(auth)
    node = (await session.execute(text("SELECT id,parent_id,node_type,code,name,status,metadata FROM twin_nodes WHERE tenant_id=:t AND id=:n"), {'t': t, 'n': node_id})).mappings().first()
    if not node: raise HTTPException(404, 'TWIN_NODE_NOT_FOUND')
    g = lambda sql: session.execute(text(sql), {'t': t, 'n': node_id})
    return {
        'node': dict(node),
        'health': next(iter((await g("SELECT health_score,severity,confidence,assessed_at FROM twin_health_assessments WHERE tenant_id=:t AND node_id=:n")).mappings().all()), None),
        'points': [dict(r) for r in (await g("""SELECT p.id,p.code,p.name,p.semantic_kind,p.canonical_unit,s.value,s.quality,s.observed_at FROM twin_points p
                    LEFT JOIN twin_point_states s ON s.tenant_id=p.tenant_id AND s.point_id=p.id WHERE p.tenant_id=:t AND p.node_id=:n ORDER BY p.code""")).mappings().all()],
        'anomalies': [dict(r) for r in (await g("SELECT anomaly_id,metric,severity,status,score,diagnostic_confidence,probable_causes,detected_at FROM operational_anomalies WHERE tenant_id=:t AND node_id=:n ORDER BY detected_at DESC LIMIT 20")).mappings().all()],
        'bindings': [dict(r) for r in (await g("SELECT identifier_system,identifier_type,identifier,confidence FROM twin_bindings WHERE tenant_id=:t AND node_id=:n")).mappings().all()],
        'ifc': next(iter((await g("SELECT e.express_id,e.entity_type,e.global_id,e.properties FROM twin_ifc_entities e WHERE e.tenant_id=:t AND (e.node_id=:n OR e.global_id IN (SELECT b.identifier FROM twin_bindings b WHERE b.tenant_id=:t AND b.node_id=:n AND b.identifier_system='IFC')) ORDER BY (e.node_id=:n) DESC LIMIT 1")).mappings().all()), None),
        'dependencies': {'upstream': [dict(r) for r in (await g("SELECT source_node_id,relation,criticality FROM twin_dependency_edges WHERE tenant_id=:t AND target_node_id=:n AND active")).mappings().all()],
                         'downstream': [dict(r) for r in (await g("SELECT target_node_id,relation,criticality FROM twin_dependency_edges WHERE tenant_id=:t AND source_node_id=:n AND active")).mappings().all()]},
    }


_MAINT_ES = {'CONDITION_BASED': 'basado en condición', 'PREVENTIVE': 'preventivo', 'CORRECTIVE': 'correctivo', 'PREDICTIVE': 'predictivo', 'INSPECTION': 'de inspección'}
_CLAIM_ES = {'correlation_with_dependency_evidence': 'correlación con evidencia de dependencias', 'temporal_precedence_only': 'solo precedencia temporal', 'causal_hypothesis': 'hipótesis causal'}
_pretty = lambda v, m: m.get(str(v), str(v).replace('_', ' ').lower())


@router.get('/nodes/{node_id}/timeline')
async def node_timeline(node_id: UUID, auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    """Flujo operativo de un equipo, en orden cronológico: anomalía -> diagnóstico -> cadena de falla -> orden de mantenimiento -> SST de la zona
    (actividades SST cuya zone_id es el propio nodo o uno de sus ancestros espaciales). Todo viene de la base; nada se simula."""
    t = {'t': _t(auth), 'n': node_id}
    if not (await session.execute(text('SELECT 1 FROM twin_nodes WHERE tenant_id=:t AND id=:n'), t)).first(): raise HTTPException(404, 'node not found')
    rows = lambda sql: session.execute(text(sql), t)
    steps: list[dict] = []
    for r in (await rows("""SELECT anomaly_id,metric,severity,status,observed_value,baseline_value,diagnostic_run_id,detected_at FROM operational_anomalies
            WHERE tenant_id=:t AND node_id=:n ORDER BY detected_at DESC LIMIT 20""")).mappings():
        steps.append({'at': r['detected_at'], 'kind': 'anomaly', 'ref': str(r['anomaly_id']), 'severity': r['severity'], 'state': 'active' if r['status'] == 'open' else 'completed',
                      'title': f"Anomalía detectada: {r['metric']}", 'detail': f"Observado {r['observed_value']:.4g} frente a base {r['baseline_value']:.4g}" if r['observed_value'] is not None and r['baseline_value'] is not None else r['metric']})
    runs = (await rows("""SELECT diagnostic_run_id,method,health_score,severity,confidence,created_at FROM twin_diagnostic_runs
            WHERE tenant_id=:t AND node_id=:n ORDER BY created_at DESC LIMIT 10""")).mappings().all()
    for r in runs:
        steps.append({'at': r['created_at'], 'kind': 'diagnosis', 'ref': str(r['diagnostic_run_id']), 'severity': r['severity'], 'state': 'completed',
                      'title': 'Diagnóstico ejecutado', 'detail': f"Método {r['method']} · salud {r['health_score']:.0f} · confianza {r['confidence']:.2f}"})
    run_ids = [r['diagnostic_run_id'] for r in runs]
    if run_ids:
        for r in (await session.execute(text("""SELECT chain_id,diagnostic_run_id,chain_confidence,claim_level,created_at FROM twin_failure_chains
                WHERE tenant_id=:t AND diagnostic_run_id = ANY(:r) ORDER BY created_at DESC"""), {'t': t['t'], 'r': run_ids})).mappings():
            steps.append({'at': r['created_at'], 'kind': 'failure_chain', 'ref': str(r['chain_id']), 'severity': None, 'state': 'completed',
                          'title': 'Cadena de falla inferida', 'detail': f"Afirmación: {_pretty(r['claim_level'], _CLAIM_ES)}" + (f" · confianza {r['chain_confidence']:.2f}" if r['chain_confidence'] else '')})
    for r in (await rows("""SELECT request_id,maintenance_type,severity,estimated_cost,approval_required,status,created_at FROM twin_maintenance_work_requests
            WHERE tenant_id=:t AND (asset_id=:n OR asset_id IN (
                SELECT CAST(b.identifier AS uuid) FROM twin_bindings b WHERE b.tenant_id=:t AND b.node_id=:n AND lower(b.identifier_type) IN ('asset_id','asset')
                AND b.identifier ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'))
            ORDER BY created_at DESC LIMIT 10""")).mappings():
        needs = bool(r['approval_required']) and str(r['status']).upper() == 'PENDING'
        steps.append({'at': r['created_at'], 'kind': 'work_request', 'ref': str(r['request_id']), 'severity': r['severity'], 'state': 'pending' if needs else 'completed',
                      'title': f"Orden de mantenimiento {_pretty(r['maintenance_type'], _MAINT_ES)}", 'detail': ('Requiere aprobación humana' if needs else 'Aprobada') + (f" · costo estimado {r['estimated_cost']:,.0f}" if r['estimated_cost'] else '')})
    for r in (await rows("""WITH RECURSIVE anc AS (SELECT id,parent_id FROM twin_nodes WHERE tenant_id=:t AND id=:n
            UNION ALL SELECT p.id,p.parent_id FROM twin_nodes p JOIN anc a ON p.id=a.parent_id WHERE p.tenant_id=:t)
            SELECT a.id,a.activity_type,a.risk_level,a.status,a.start_at,a.updated_at FROM sst_activities a
            WHERE a.tenant_id=:t AND a.zone_id IN (SELECT id FROM anc) ORDER BY a.updated_at DESC LIMIT 10""")).mappings():
        st = str(r['status'])
        steps.append({'at': r['updated_at'], 'kind': 'sst', 'ref': str(r['id']), 'severity': r['risk_level'], 'state': 'blocked' if st == 'blocked' else ('completed' if st == 'approved' else 'active'),
                      'title': f"SST · {r['activity_type']}", 'detail': f"Riesgo {r['risk_level']} · estado {st}"})
    steps.sort(key=lambda s: s['at'])
    return {'node_id': str(node_id), 'steps': steps}


@router.get('/bim/health-map')
async def health_map(auth: AuthContext = Depends(get_auth_context), session: AsyncSession = Depends(get_tenant_session)):
    """Salud por GlobalId IFC en UNA consulta (el visor tiñe todo el modelo con esto). Si un GUID tiene un nodo operativo enlazado, gana sobre el nodo técnico de la importación."""
    rows = (await session.execute(text("""
        SELECT b.identifier AS global_id, n.id AS node_id, n.name, n.node_type, h.health_score, h.severity AS health_severity,
               (SELECT count(*) FROM operational_anomalies a WHERE a.tenant_id=:t AND a.node_id=n.id AND a.status='open') AS open_anomalies,
               (SELECT a.severity FROM operational_anomalies a WHERE a.tenant_id=:t AND a.node_id=n.id AND a.status='open'
                 ORDER BY CASE a.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END LIMIT 1) AS worst_severity
        FROM twin_bindings b JOIN twin_nodes n ON n.id=b.node_id AND n.tenant_id=b.tenant_id
        LEFT JOIN twin_health_assessments h ON h.node_id=n.id AND h.tenant_id=n.tenant_id
        WHERE b.tenant_id=:t AND b.identifier_system='IFC' AND (n.node_type NOT LIKE 'ifc%' OR NOT EXISTS (
              SELECT 1 FROM twin_bindings b2 JOIN twin_nodes n2 ON n2.id=b2.node_id AND n2.tenant_id=b2.tenant_id
              WHERE b2.tenant_id=:t AND b2.identifier_system='IFC' AND b2.identifier=b.identifier AND n2.node_type NOT LIKE 'ifc%'))
        ORDER BY b.identifier LIMIT 5000"""), {'t': _t(auth)})).mappings().all()
    return [{'global_id': r['global_id'], 'node_id': str(r['node_id']), 'name': r['name'], 'node_type': r['node_type'], 'health_score': r['health_score'],
             'health_severity': r['health_severity'], 'open_anomalies': r['open_anomalies'], 'worst_severity': r['worst_severity']} for r in rows]
