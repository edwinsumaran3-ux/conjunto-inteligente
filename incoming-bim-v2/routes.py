"""HTTP API: generate / approve / verify structural designs."""
from __future__ import annotations
import uuid, hashlib, os
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, UploadFile, File, Response
from fastapi.responses import FileResponse
from app.schemas import (DesignRequest, DesignRecord, DesignStatus,
                         ProfessionalLicense, EngineeringReport)
from app.services.orchestrator import generate_design
from app.services.store import init_db, save_record, get_record
from app.security.signing import SigningService, artifact_digest, canonical_dumps
from app.config import get_settings

router = APIRouter()
_settings = get_settings()
_signer: SigningService | None = None


def get_signer() -> SigningService:
    global _signer
    if _signer is None:
        _signer = SigningService(_settings.ed25519_private_key_path,
                                 _settings.ed25519_public_key_path,
                                 _settings.org_did)
    return _signer


def _artifact_dir(design_id: uuid.UUID) -> str:
    d = os.path.join(_settings.output_dir, str(design_id))
    os.makedirs(d, exist_ok=True)
    return d


@router.post("/design/generate", response_model=DesignRecord, status_code=201)
async def generate(req: DesignRequest):
    """Genera plano estructural (.dxf) + memoria de calculo. Estado: DRAFT.

    No constituye plano certificado. Requiere aprobacion profesional.
    """
    await init_db()
    rec, dxf, memo = generate_design(req)
    d = _artifact_dir(rec.design_id)
    dxf_path = os.path.join(d, f"{rec.design_id}_foundation.dxf")
    memo_path = os.path.join(d, f"{rec.design_id}_memo.json")
    with open(dxf_path, "wb") as f:
        f.write(dxf)
    with open(memo_path, "wb") as f:
        f.write(memo)
    rec.dxf_path = dxf_path
    rec.calc_memo_path = memo_path
    rec.sha256 = hashlib.sha256(dxf + memo).hexdigest()
    await save_record(rec, rec.report.model_dump_json())
    return rec


@router.post("/design/{design_id}/approve", response_model=DesignRecord)
async def approve(design_id: uuid.UUID, license: ProfessionalLicense):
    """Transicion DRAFT/UNDER_REVIEW -> APPROVED con firma Ed25519 del profesional."""
    row = await get_record(design_id)
    if row is None:
        raise HTTPException(404, "design not found")
    if row.status == DesignStatus.APPROVED.value:
        raise HTTPException(409, "already approved")
    report = EngineeringReport.model_validate_json(row.report_json)
    if not report.all_checks_pass:
        raise HTTPException(422, "no se puede aprobar: verificaciones estructurales fallidas")
    d = _artifact_dir(design_id)
    try:
        dxf = open(os.path.join(d, f"{design_id}_foundation.dxf"), "rb").read()
        memo = open(os.path.join(d, f"{design_id}_memo.json"), "rb").read()
    except FileNotFoundError:
        raise HTTPException(410, "artifacts missing")
    digest = artifact_digest(dxf, memo)
    payload = get_signer().build_payload(project_id=row.project_id, design_id=str(design_id),
                                         revision="R0", license_no=license.license_number,
                                         engineer=license.full_name, digest=digest)
    # sidecar de firma verificable
    with open(os.path.join(d, f"{design_id}.approval.jws"), "w") as f:
        f.write(get_signer().sign(payload))
    row.status = DesignStatus.APPROVED.value
    row.sha256 = digest
    row.signature = get_signer().sign(payload)
    from app.services.store import Session
    async with Session() as s:
        s.add(row)
        await s.commit()
    return DesignRecord(design_id=uuid.UUID(row.design_id), project_id=uuid.UUID(row.project_id),
                        status=DesignStatus.APPROVED, sha256=digest,
                        signature=row.signature, signer_did=_settings.org_did)


@router.get("/design/{design_id}/verify")
async def verify(design_id: uuid.UUID):
    """Verifica integridad + firma profesional de los artefactos."""
    row = await get_record(design_id)
    if row is None or not row.signature:
        raise HTTPException(404, "no signed record")
    d = _artifact_dir(design_id)
    dxf = open(os.path.join(d, f"{design_id}_foundation.dxf"), "rb").read()
    memo = open(os.path.join(d, f"{design_id}_memo.json"), "rb").read()
    digest = artifact_digest(dxf, memo)
    payload = get_signer().build_payload(project_id=row.project_id, design_id=str(design_id),
                                         revision="R0", license_no="*",
                                         engineer="*", digest=digest)
    import base64, json as _json
    payload_b64 = row.signature.split(".")[1]
    body = _json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))
    # reconstruir payload exacto con datos del firmante registrado
    payload = get_signer().build_payload(project_id=row.project_id, design_id=str(design_id),
                                         revision="R0", license_no=body["license"],
                                         engineer=body["engineer"], digest=digest)
    ok = (digest == body["artifactDigest"]) and get_signer().verify(row.signature, payload)
    return {"design_id": str(design_id), "status": row.status,
            "integrity_ok": digest == body["artifactDigest"],
            "signature_ok": ok, "signer": body.get("engineer"), "did": body.get("issuer")}


@router.get("/design/{design_id}/dxf")
async def download_dxf(design_id: uuid.UUID):
    row = await get_record(design_id)
    if row is None:
        raise HTTPException(404, "not found")
    p = os.path.join(_artifact_dir(design_id), f"{design_id}_foundation.dxf")
    return FileResponse(p, media_type="application/dxf", filename=f"{design_id}.dxf")
