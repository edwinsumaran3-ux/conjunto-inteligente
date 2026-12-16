"""Tenant-scoped structural design drafts and downloadable artifacts."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from .engine.orchestrator import generate_design
from .schemas import DesignRequest, EngineeringReport


router = APIRouter(prefix="/structural-design-v2", tags=["structural-design-v2"])


def _report_payload(report: EngineeringReport) -> dict[str, Any]:
    payload = report.model_dump(mode="json")
    payload["implemented_preliminary_checks_pass"] = payload.pop("all_checks_pass")
    payload["delivery_state"] = "DRAFT"
    payload["professional_validation_required"] = True
    payload["construction_authorized"] = False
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
    digest = _artifact_digest(
        dxf,
        memo,
        request_json.encode("utf-8"),
        report_json.encode("utf-8"),
    )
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
) -> dict[str, Any]:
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
