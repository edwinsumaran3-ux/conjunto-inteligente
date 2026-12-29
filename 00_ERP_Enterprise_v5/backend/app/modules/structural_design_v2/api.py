"""Tenant-scoped structural design drafts and proposal acceptance workflow."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Mapping
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from .engine.orchestrator import generate_design
from .schemas import CreateProposalRequest, DesignRequest, EngineeringReport


router = APIRouter(prefix="/structural-design-v2", tags=["structural-design-v2"])


class AcceptProposalRequest(BaseModel):
    accepted: bool
    comment: str = Field(default="", max_length=4000)


class ProfessionalSubmissionRequest(BaseModel):
    professional_identity_id: UUID
    professional_signature_id: UUID | None = None
    timestamp_token_id: UUID | None = None
    final_dxf_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    final_ifc_sha256: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    memo_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


def _report_payload(report: EngineeringReport) -> dict[str, Any]:
    payload = report.model_dump(mode="json")
    payload["implemented_preliminary_checks_pass"] = payload.pop("all_checks_pass")
    payload["delivery_state"] = "DRAFT"
    payload["professional_validation_required"] = True
    payload["construction_authorized"] = False
    payload["normative_status"] = "NOT_ESTABLISHED"
    payload["nsr10_compliant"] = False
    return payload


def _artifact_digest(*blobs: bytes) -> str:
    digest = hashlib.sha256()
    for blob in blobs:
        digest.update(len(blob).to_bytes(8, "big"))
        digest.update(blob)
    return digest.hexdigest()


def _canonical_json(value: dict) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


async def _record_proposal_event(
    session: AsyncSession,
    tenant_id: UUID,
    proposal_id: UUID,
    actor_id: UUID,
    event_type: str,
    from_status: str | None,
    to_status: str,
    payload: dict[str, Any],
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO structural_proposal_events(
                tenant_id, proposal_id, event_type, from_status, to_status,
                actor_id, payload
            )
            VALUES(
                :tenant, :proposal, :event_type, :from_status, :to_status,
                :actor, CAST(:payload AS jsonb)
            )
            """
        ),
        {
            "tenant": tenant_id,
            "proposal": proposal_id,
            "event_type": event_type,
            "from_status": from_status,
            "to_status": to_status,
            "actor": actor_id,
            "payload": _canonical_json(payload),
        },
    )


async def _commit_session(session: AsyncSession) -> None:
    commit = getattr(session, "commit", None)
    if callable(commit):
        await commit()


@router.post("/proposals", status_code=201)
async def create_proposal(
    request: CreateProposalRequest,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    tenant_id = UUID(auth.tenant_id)
    proposal_id = uuid4()
    requirements = request.requirements.model_dump(mode="json")
    await session.execute(
        text(
            """
            INSERT INTO structural_project_proposals(
                id, tenant_id, project_id, title, status, requirements_json, created_by
            )
            VALUES(
                :id, :tenant, :project, :title, 'DRAFT_REQUIREMENTS',
                CAST(:requirements AS jsonb), :actor
            )
            """
        ),
        {
            "id": proposal_id,
            "tenant": tenant_id,
            "project": request.project_id,
            "title": request.title,
            "requirements": _canonical_json(requirements),
            "actor": UUID(auth.subject_id),
        },
    )
    await _record_proposal_event(
        session,
        tenant_id,
        proposal_id,
        UUID(auth.subject_id),
        "PROPOSAL_CREATED",
        None,
        "DRAFT_REQUIREMENTS",
        {"title": request.title},
    )
    await _commit_session(session)
    return {
        "proposal_id": str(proposal_id),
        "project_id": str(request.project_id),
        "title": request.title,
        "status": "DRAFT_REQUIREMENTS",
        "requirements": requirements,
        "construction_authorized": False,
        "professional_validation_required": True,
    }


@router.post("/proposals/{proposal_id}/submit")
async def submit_requirements(
    proposal_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    tenant_id = UUID(auth.tenant_id)
    row = (
        await session.execute(
            text(
                """
                SELECT status FROM structural_project_proposals
                WHERE tenant_id=:tenant AND id=:proposal
                """
            ),
            {"tenant": tenant_id, "proposal": proposal_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if row["status"] not in {"DRAFT_REQUIREMENTS", "REJECTED"}:
        raise HTTPException(status_code=409, detail="Proposal requirements are already submitted")
    await session.execute(
        text(
            """
            UPDATE structural_project_proposals
            SET status='SUBMITTED_REQUIREMENTS', updated_at=now()
            WHERE tenant_id=:tenant AND id=:proposal
            """
        ),
        {"tenant": tenant_id, "proposal": proposal_id},
    )
    await _record_proposal_event(
        session,
        tenant_id,
        proposal_id,
        UUID(auth.subject_id),
        "REQUIREMENTS_SUBMITTED",
        row["status"],
        "SUBMITTED_REQUIREMENTS",
        {},
    )
    await _commit_session(session)
    return {
        "proposal_id": str(proposal_id),
        "status": "SUBMITTED_REQUIREMENTS",
        "construction_authorized": False,
    }


@router.post("/proposals/{proposal_id}/accept")
async def accept_proposal(
    proposal_id: UUID,
    request: AcceptProposalRequest,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    tenant_id = UUID(auth.tenant_id)
    row = (
        await session.execute(
            text(
                """
                SELECT status FROM structural_project_proposals
                WHERE tenant_id=:tenant AND id=:proposal
                """
            ),
            {"tenant": tenant_id, "proposal": proposal_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if row["status"] != "PROPOSAL_READY":
        raise HTTPException(status_code=409, detail="Proposal is not ready for acceptance")
    target = "CLIENT_ACCEPTED" if request.accepted else "REJECTED"
    await session.execute(
        text(
            """
            UPDATE structural_project_proposals
            SET status=:target,
                accepted_by=:actor,
                accepted_at=CASE WHEN :accepted THEN now() ELSE NULL END,
                updated_at=now()
            WHERE tenant_id=:tenant AND id=:proposal
            """
        ),
        {
            "target": target,
            "actor": UUID(auth.subject_id),
            "accepted": request.accepted,
            "tenant": tenant_id,
            "proposal": proposal_id,
        },
    )
    await _record_proposal_event(
        session,
        tenant_id,
        proposal_id,
        UUID(auth.subject_id),
        "CLIENT_ACCEPTANCE" if request.accepted else "CLIENT_REJECTION",
        "PROPOSAL_READY",
        target,
        {"comment": request.comment},
    )
    await _commit_session(session)
    return {
        "proposal_id": str(proposal_id),
        "status": target,
        "construction_authorized": False,
        "professional_validation_required": True,
    }


@router.post("/proposals/{proposal_id}/professional-submit")
async def professional_submit(
    proposal_id: UUID,
    request: ProfessionalSubmissionRequest,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    tenant_id = UUID(auth.tenant_id)
    row = (
        await session.execute(
            text(
                """
                SELECT status FROM structural_project_proposals
                WHERE tenant_id=:tenant AND id=:proposal
                """
            ),
            {"tenant": tenant_id, "proposal": proposal_id},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if row["status"] != "CLIENT_ACCEPTED":
        raise HTTPException(status_code=409, detail="Client acceptance is required before professional submission")
    identity = (
        await session.execute(
            text(
                """
                SELECT id, copnia_verification_status, expires_at
                FROM professional_identity_records
                WHERE tenant_id=:tenant AND id=:identity
                """
            ),
            {"tenant": tenant_id, "identity": request.professional_identity_id},
        )
    ).mappings().first()
    if identity is None:
        raise HTTPException(status_code=422, detail="Professional identity not found")
    if identity["copnia_verification_status"] != "VERIFIED":
        raise HTTPException(status_code=422, detail="Professional identity must be COPNIA-verified")
    if identity["expires_at"] is not None and identity["expires_at"] < date.today():
        raise HTTPException(status_code=422, detail="Professional identity is expired")
    if request.professional_signature_id is None:
        raise HTTPException(status_code=422, detail="Cryptographic professional signature is required")
    if request.timestamp_token_id is None:
        raise HTTPException(status_code=422, detail="RFC 3161 institutional timestamp is required")
    signature = (
        await session.execute(
            text(
                """
                SELECT id, cryptographic_verification_status
                FROM professional_validation_records
                WHERE tenant_id=:tenant AND id=:signature_id
                """
            ),
            {"tenant": tenant_id, "signature_id": request.professional_signature_id},
        )
    ).mappings().first()
    if signature is None or signature["cryptographic_verification_status"] != "VERIFIED":
        raise HTTPException(status_code=422, detail="Professional signature is missing or not cryptographically verified")
    timestamp = (
        await session.execute(
            text(
                """
                SELECT id, verification_status
                FROM timestamp_tokens
                WHERE tenant_id=:tenant AND id=:timestamp_id
                """
            ),
            {"tenant": tenant_id, "timestamp_id": request.timestamp_token_id},
        )
    ).mappings().first()
    if timestamp is None or timestamp["verification_status"] != "VERIFIED":
        raise HTTPException(status_code=422, detail="RFC 3161 timestamp is missing or not verified")
    if request.final_ifc_sha256 == request.final_dxf_sha256:
        raise HTTPException(status_code=422, detail="DXF and IFC hashes must identify distinct artifacts")
    combined = (
        request.final_dxf_sha256
        + request.final_ifc_sha256
        + (request.memo_sha256 or "")
    )
    content_sha256 = hashlib.sha256(combined.encode("ascii")).hexdigest()
    await session.execute(
        text(
            """
            UPDATE structural_project_proposals
            SET status='PROFESSIONAL_VALIDATED',
                professional_identity_id=:identity,
                professional_signature_id=:signature,
                content_sha256=:content_sha,
                updated_at=now()
            WHERE tenant_id=:tenant AND id=:proposal
            """
        ),
        {
            "identity": request.professional_identity_id,
            "signature": request.professional_signature_id,
            "content_sha": content_sha256,
            "tenant": tenant_id,
            "proposal": proposal_id,
        },
    )
    await _record_proposal_event(
        session,
        tenant_id,
        proposal_id,
        UUID(auth.subject_id),
        "PROFESSIONAL_SUBMISSION",
        "CLIENT_ACCEPTED",
        "PROFESSIONAL_VALIDATED",
        {
            "professional_identity_id": str(request.professional_identity_id),
            "professional_signature_id": str(request.professional_signature_id),
            "timestamp_token_id": str(request.timestamp_token_id),
            "final_dxf_sha256": request.final_dxf_sha256,
            "final_ifc_sha256": request.final_ifc_sha256,
            "memo_sha256": request.memo_sha256,
        },
    )
    await _commit_session(session)
    return {
        "proposal_id": str(proposal_id),
        "status": "PROFESSIONAL_VALIDATED",
        "content_sha256": content_sha256,
        "construction_authorized": False,
        "professional_validation_required": True,
        "construction_status": "PENDING_AUTHORITY_APPROVAL",
    }


async def _get_row(
    design_id: UUID,
    auth: AuthContext,
    session: AsyncSession,
) -> Mapping[str, Any]:
    row = (
        await session.execute(
            text(
                """
                SELECT id, project_id, revision, status, request_json, report_json,
                       dxf_data, memo_data, artifact_sha256, created_at
                FROM structural_design_v2_records
                WHERE id=:design_id AND tenant_id=:tenant_id
                """
            ),
            {"design_id": design_id, "tenant_id": UUID(auth.tenant_id)},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Structural design not found")
    return row


@router.post("/designs", status_code=201)
async def create_design(
    request: DesignRequest,
    response: Response,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    record, dxf, memo = await run_in_threadpool(generate_design, request)
    request_json = _canonical_json(request.model_dump(mode="json"))
    report_payload = _report_payload(record.report)
    report_json = _canonical_json(report_payload)
    digest = _artifact_digest(dxf, memo, request_json.encode("utf-8"), report_json.encode("utf-8"))
    await session.execute(
        text(
            """
            INSERT INTO structural_design_v2_records (
                id, tenant_id, project_id, revision, status, request_json,
                report_json, dxf_data, memo_data, artifact_sha256, created_by
            )
            VALUES (
                :id, :tenant_id, :project_id, :revision, 'DRAFT',
                CAST(:request_json AS jsonb), CAST(:report_json AS jsonb),
                :dxf_data, :memo_data, :artifact_sha256, :created_by
            )
            """
        ),
        {
            "id": record.design_id,
            "tenant_id": UUID(auth.tenant_id),
            "project_id": record.project_id,
            "revision": request.revision,
            "request_json": request_json,
            "report_json": report_json,
            "dxf_data": dxf,
            "memo_data": memo,
            "artifact_sha256": digest,
            "created_by": UUID(auth.subject_id),
        },
    )
    await _commit_session(session)
    response.headers["x-professional-validation-required"] = "true"
    response.headers["x-professional-validation-state"] = "PENDING_PROFESSIONAL_VALIDATION"
    response.headers["x-delivery-state"] = "DRAFT"
    return {
        "design_id": str(record.design_id),
        "project_id": str(record.project_id),
        "revision": request.revision,
        "status": "DRAFT",
        "artifact_sha256": digest,
        "report": report_payload,
        "artifacts": {
            "dxf": f"/api/v1/structural-design-v2/designs/{record.design_id}/dxf",
            "memo": f"/api/v1/structural-design-v2/designs/{record.design_id}/memo",
            "verify": f"/api/v1/structural-design-v2/designs/{record.design_id}/verify",
        },
        "professional_validation_required": True,
        "construction_authorized": False,
        "professional_validation": {
            "endpoint": "/api/v1/digital-twin/bim/design/professional-validation",
            "project_id": str(record.project_id),
            "deliverable_id": str(record.design_id),
            "deliverable_version": request.revision,
            "content_sha256": digest,
        },
    }


@router.get("/designs")
async def list_designs(
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT id, project_id, revision, status, artifact_sha256, created_at
                FROM structural_design_v2_records
                WHERE tenant_id=:tenant_id
                ORDER BY created_at DESC, id
                LIMIT :limit
                """
            ),
            {"tenant_id": UUID(auth.tenant_id), "limit": limit},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


@router.get("/designs/{design_id}")
async def read_design(
    design_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    row = await _get_row(design_id, auth, session)
    return {
        "design_id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "revision": row["revision"],
        "status": row["status"],
        "artifact_sha256": row["artifact_sha256"],
        "request": row["request_json"],
        "report": row["report_json"],
        "created_at": row["created_at"],
        "professional_validation_required": True,
        "construction_authorized": False,
    }


@router.get("/designs/{design_id}/dxf")
async def download_dxf(
    design_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> Response:
    row = await _get_row(design_id, auth, session)
    return Response(
        content=bytes(row["dxf_data"]),
        media_type="application/dxf",
        headers={
            "Content-Disposition": f'attachment; filename="structural-{design_id}.dxf"',
            "x-delivery-state": "DRAFT",
            "x-professional-validation-required": "true",
            "x-construction-authorized": "false",
        },
    )


@router.get("/designs/{design_id}/memo")
async def download_memo(
    design_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> Response:
    row = await _get_row(design_id, auth, session)
    return Response(
        content=bytes(row["memo_data"]),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="structural-{design_id}-memo.txt"',
            "x-delivery-state": "DRAFT",
            "x-professional-validation-required": "true",
            "x-construction-authorized": "false",
        },
    )


@router.get("/designs/{design_id}/verify")
async def verify_artifacts(
    design_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    row = await _get_row(design_id, auth, session)
    request_json = _canonical_json(row["request_json"])
    report_json = _canonical_json(row["report_json"])
    digest = _artifact_digest(
        bytes(row["dxf_data"]),
        bytes(row["memo_data"]),
        request_json.encode("utf-8"),
        report_json.encode("utf-8"),
    )
    return {
        "design_id": str(design_id),
        "integrity_ok": digest == row["artifact_sha256"],
        "artifact_sha256": row["artifact_sha256"],
        "verified_sha256": digest,
        "signature_verified": False,
        "professional_validation_required": True,
        "construction_authorized": False,
    }
