from __future__ import annotations

import asyncio
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.core.outbox import enqueue
from backend.app.modules.digital_twin.domain.takeoff import ENGINE_VERSION

router = APIRouter(prefix="/digital-twin/takeoffs", tags=["digital-twin-takeoff"])
MAX_IFC_BYTES = 20_000_000
MAX_REPORT_ROWS = 100_000
_RUN_PERMISSION = {"admin", "bim:takeoff:run"}
_READ_PERMISSION = {"admin", "bim:takeoff:read", "bim:takeoff:run"}


class TakeoffRunIn(BaseModel):
    model_version_id: UUID
    cde_document_id: UUID
    ruleset_version: str = Field(default="ifc-qto-geometry-v1", min_length=1, max_length=80)


def _extract_report_ifc_inventory(
    content: bytes,
    budget_lines: list[dict[str, Any]],
) -> dict[str, Any]:
    from backend.app.modules.digital_twin.domain.cs05_budget import extract_cs05_inventory

    source_ids = {
        global_id
        for line in budget_lines
        for global_id in line.get("source_global_ids") or []
    }
    with tempfile.TemporaryDirectory(prefix="takeoff-report-") as directory:
        ifc_path = Path(directory) / "source.ifc"
        ifc_path.write_bytes(content)
        return extract_cs05_inventory(ifc_path, source_ids)


def _require_role(auth: AuthContext, allowed: set[str]) -> None:
    if not auth.roles.intersection(allowed):
        raise HTTPException(status_code=403, detail="TAKEOFF_PERMISSION_REQUIRED")


@router.post("/runs", status_code=202)
async def create_takeoff_run(
    body: TakeoffRunIn,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=160),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _RUN_PERMISSION)
    tenant = UUID(auth.tenant_id)
    source = (await session.execute(text("""
        SELECT v.id AS model_version_id, d.id AS cde_document_id, d.revision,
               d.content_sha256 AS document_sha256, d.lifecycle_state,
               f.content_sha256 AS file_sha256, f.size_bytes
          FROM twin_model_versions v
          JOIN twin_cde_documents d
            ON d.tenant_id = v.tenant_id AND d.model_version_id = v.id
          JOIN twin_model_files f
            ON f.tenant_id = v.tenant_id AND f.model_version_id = v.id
         WHERE v.tenant_id = :tenant
           AND v.id = :model_version_id
           AND d.id = :document_id
    """), {
        "tenant": tenant,
        "model_version_id": body.model_version_id,
        "document_id": body.cde_document_id,
    })).mappings().first()
    if not source:
        raise HTTPException(status_code=404, detail="IFC_MODEL_OR_DOCUMENT_NOT_FOUND")
    if source["lifecycle_state"] == "ARCHIVED":
        raise HTTPException(status_code=409, detail="IFC_DOCUMENT_ARCHIVED")
    if source["size_bytes"] is None or int(source["size_bytes"]) > MAX_IFC_BYTES:
        raise HTTPException(status_code=413, detail="IFC_FILE_SIZE_LIMIT_EXCEEDED")
    input_sha256 = str(source["file_sha256"]).lower()
    if not input_sha256 or input_sha256 != str(source["document_sha256"]).lower():
        raise HTTPException(status_code=409, detail="IFC_DOCUMENT_HASH_MISMATCH")

    existing = (await session.execute(text("""
        SELECT id, model_version_id, cde_document_id, input_sha256, ruleset_version, status
          FROM takeoff_runs
         WHERE tenant_id = :tenant AND idempotency_key = :idempotency_key
    """), {"tenant": tenant, "idempotency_key": idempotency_key})).mappings().first()
    if existing:
        same_request = (
            existing["model_version_id"] == body.model_version_id
            and existing["cde_document_id"] == body.cde_document_id
            and existing["input_sha256"] == input_sha256
            and existing["ruleset_version"] == body.ruleset_version
        )
        if not same_request:
            raise HTTPException(status_code=409, detail="IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_INPUT")
        return {
            "run_id": str(existing["id"]),
            "status": existing["status"],
            "status_url": f"/api/v1/digital-twin/takeoffs/runs/{existing['id']}",
            "input_sha256": input_sha256,
            "idempotent_replay": True,
        }

    run_id = await session.scalar(text("""
        INSERT INTO takeoff_runs (
            tenant_id, model_version_id, cde_document_id, cde_revision_id,
            input_sha256, ruleset_version, engine_version, idempotency_key
        ) VALUES (
            :tenant, :model_version_id, :document_id, :revision,
            :input_sha256, :ruleset_version, :engine_version, :idempotency_key
        )
        ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
        RETURNING id
    """), {
        "tenant": tenant,
        "model_version_id": body.model_version_id,
        "document_id": body.cde_document_id,
        "revision": source["revision"],
        "input_sha256": input_sha256,
        "ruleset_version": body.ruleset_version,
        "engine_version": ENGINE_VERSION,
        "idempotency_key": idempotency_key,
    })
    if run_id is None:
        existing = (await session.execute(text("""
            SELECT id, model_version_id, cde_document_id, input_sha256, ruleset_version, status
              FROM takeoff_runs
             WHERE tenant_id = :tenant AND idempotency_key = :idempotency_key
        """), {"tenant": tenant, "idempotency_key": idempotency_key})).mappings().first()
        if not existing:
            raise HTTPException(status_code=409, detail="TAKEOFF_IDEMPOTENCY_CONFLICT")
        same_request = (
            existing["model_version_id"] == body.model_version_id
            and existing["cde_document_id"] == body.cde_document_id
            and existing["input_sha256"] == input_sha256
            and existing["ruleset_version"] == body.ruleset_version
        )
        if not same_request:
            raise HTTPException(status_code=409, detail="IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_INPUT")
        return {
            "run_id": str(existing["id"]),
            "status": existing["status"],
            "status_url": f"/api/v1/digital-twin/takeoffs/runs/{existing['id']}",
            "input_sha256": input_sha256,
            "idempotent_replay": True,
        }

    payload = {
        "run_id": str(run_id),
        "model_version_id": str(body.model_version_id),
        "cde_document_id": str(body.cde_document_id),
        "cde_revision_id": source["revision"],
        "input_sha256": input_sha256,
        "ruleset_version": body.ruleset_version,
        "engine_version": ENGINE_VERSION,
    }
    await session.execute(text("""
        INSERT INTO takeoff_run_events (tenant_id, run_id, event_type, payload)
        VALUES (:tenant, :run_id, 'takeoff.run.accepted', CAST(:payload AS jsonb))
    """), {"tenant": tenant, "run_id": run_id, "payload": json.dumps(payload)})
    await enqueue(
        session, tenant, "takeoff.run.accepted", "takeoff_run", run_id, payload,
        producer="digital_twin.takeoff",
    )
    return {
        "run_id": str(run_id),
        "status": "queued",
        "status_url": f"/api/v1/digital-twin/takeoffs/runs/{run_id}",
        "input_sha256": input_sha256,
        "idempotent_replay": False,
    }


@router.get("/models/{model_version_id}/latest")
async def get_latest_takeoff_run(
    model_version_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    tenant = UUID(auth.tenant_id)
    row = (await session.execute(text("""
        SELECT r.id, r.status, r.costing_status,
               (SELECT count(*) FROM takeoff_budget_lines b
                 WHERE b.tenant_id = r.tenant_id AND b.run_id = r.id) AS budget_line_count
          FROM takeoff_runs r
         WHERE r.tenant_id = :tenant AND r.model_version_id = :model_version_id
         ORDER BY r.created_at DESC, r.id DESC
         LIMIT 1
    """), {
        "tenant": tenant,
        "model_version_id": model_version_id,
    })).mappings().first()
    if not row:
        return {
            "model_version_id": str(model_version_id),
            "run_id": None,
            "status": None,
            "costing_status": None,
            "budget_line_count": 0,
        }
    return {
        "model_version_id": str(model_version_id),
        "run_id": str(row["id"]),
        "status": row["status"],
        "costing_status": row["costing_status"],
        "budget_line_count": int(row["budget_line_count"]),
    }


@router.get("/runs/{run_id}")
async def get_takeoff_run(
    run_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    row = (await session.execute(text("""
        SELECT id, model_version_id, cde_document_id, cde_revision_id,
               input_sha256, ruleset_version, engine_version, status,
               contract_status, costing_status, summary, issues, output_sha256,
               error_code, created_at, started_at, completed_at
          FROM takeoff_runs
         WHERE tenant_id = :tenant AND id = :run_id
    """), {"tenant": UUID(auth.tenant_id), "run_id": run_id})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="TAKEOFF_RUN_NOT_FOUND")
    return {key: value for key, value in dict(row).items()}


@router.get("/runs/{run_id}/quantities")
async def list_takeoff_quantities(
    run_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    tenant = UUID(auth.tenant_id)
    run = (await session.execute(text("""
        SELECT status FROM takeoff_runs WHERE tenant_id = :tenant AND id = :run_id
    """), {"tenant": tenant, "run_id": run_id})).mappings().first()
    if not run:
        raise HTTPException(status_code=404, detail="TAKEOFF_RUN_NOT_FOUND")
    if run["status"] not in {"completed", "completed_with_warnings"}:
        raise HTTPException(status_code=409, detail="TAKEOFF_RUN_NOT_COMPLETE")
    total = await session.scalar(text("""
        SELECT count(*) FROM takeoff_quantities WHERE tenant_id = :tenant AND run_id = :run_id
    """), {"tenant": tenant, "run_id": run_id})
    rows = (await session.execute(text("""
        SELECT global_id, express_id, entity_class, quantity_code, magnitude,
               value::text AS value, unit, method, status, evidence
          FROM takeoff_quantities
         WHERE tenant_id = :tenant AND run_id = :run_id
         ORDER BY express_id, quantity_code
         LIMIT :limit OFFSET :offset
    """), {"tenant": tenant, "run_id": run_id, "limit": limit, "offset": offset})).mappings().all()
    return {
        "run_id": str(run_id),
        "status": run["status"],
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
        "items": [dict(row) for row in rows],
    }


@router.get("/runs/{run_id}/comparisons")
async def list_takeoff_comparisons(
    run_id: UUID,
    status: str | None = Query(default=None, pattern="^(pass|conflict|not_comparable)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    tenant = UUID(auth.tenant_id)
    run = (await session.execute(text("""
        SELECT status FROM takeoff_runs WHERE tenant_id = :tenant AND id = :run_id
    """), {"tenant": tenant, "run_id": run_id})).mappings().first()
    if not run:
        raise HTTPException(status_code=404, detail="TAKEOFF_RUN_NOT_FOUND")
    if run["status"] not in {"completed", "completed_with_warnings"}:
        raise HTTPException(status_code=409, detail="TAKEOFF_RUN_NOT_COMPLETE")
    filters = ["tenant_id = :tenant", "run_id = :run_id"]
    params = {"tenant": tenant, "run_id": run_id, "limit": limit, "offset": offset}
    if status:
        filters.append("status = :status")
        params["status"] = status
    where = " AND ".join(filters)
    total = await session.scalar(text(
        f"SELECT count(*) FROM takeoff_comparisons WHERE {where}"
    ), params)
    rows = (await session.execute(text(f"""
        SELECT global_id, express_id, quantity_code, magnitude, unit,
               qto_value::text AS qto_value, geometry_value::text AS geometry_value,
               relative_delta::text AS relative_delta, threshold::text AS threshold,
               status, reason
          FROM takeoff_comparisons
         WHERE {where}
         ORDER BY express_id, quantity_code
         LIMIT :limit OFFSET :offset
    """), params)).mappings().all()
    return {
        "run_id": str(run_id),
        "status": run["status"],
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
        "items": [dict(row) for row in rows],
    }


@router.get("/runs/{run_id}/budget")
async def list_takeoff_budget(
    run_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    tenant = UUID(auth.tenant_id)
    run = (await session.execute(text("""
        SELECT status, costing_status, summary
          FROM takeoff_runs WHERE tenant_id = :tenant AND id = :run_id
    """), {"tenant": tenant, "run_id": run_id})).mappings().first()
    if not run:
        raise HTTPException(status_code=404, detail="TAKEOFF_RUN_NOT_FOUND")
    if run["status"] not in {"completed", "completed_with_warnings"}:
        raise HTTPException(status_code=409, detail="TAKEOFF_RUN_NOT_COMPLETE")
    total = int(await session.scalar(text("""
        SELECT count(*) FROM takeoff_budget_lines
         WHERE tenant_id = :tenant AND run_id = :run_id
    """), {"tenant": tenant, "run_id": run_id}) or 0)
    if total > MAX_REPORT_ROWS:
        raise HTTPException(status_code=413, detail="TAKEOFF_REPORT_ROW_LIMIT_EXCEEDED")
    rows = (await session.execute(text("""
        SELECT line_number, chapter, item, code, product, brand, category,
               line_type, quantity_status, price_source, country_code, currency, unit,
               work_quantity::text AS work_quantity,
               waste_fraction::text AS waste_fraction, rounding,
               purchase_quantity::text AS purchase_quantity,
               unit_price_min::text AS unit_price_min,
               unit_price_average::text AS unit_price_average,
               unit_price_max::text AS unit_price_max,
               subtotal_min::text AS subtotal_min,
               subtotal_average::text AS subtotal_average,
               subtotal_max::text AS subtotal_max, rule_expression,
               source_global_ids, price_observation_id, price_source_name,
               price_source_reference, price_observed_on, tax_treatment, price_notes
          FROM takeoff_budget_lines
         WHERE tenant_id = :tenant AND run_id = :run_id
         ORDER BY line_number
    """), {"tenant": tenant, "run_id": run_id})).mappings().all()
    return {
        "run_id": str(run_id),
        "status": run["status"],
        "costing_status": run["costing_status"],
        "summary": run["summary"],
        "total": total,
        "items": [dict(row) for row in rows],
    }


@router.get("/runs/{run_id}/report")
async def download_takeoff_report(
    run_id: UUID,
    format: Literal["xlsx", "html"] = Query(default="xlsx"),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    _require_role(auth, _READ_PERMISSION)
    tenant = UUID(auth.tenant_id)
    row = (await session.execute(text("""
        SELECT id, model_version_id, cde_document_id, cde_revision_id,
               input_sha256, ruleset_version, engine_version, status,
               contract_status, costing_status, summary, issues, output_sha256
          FROM takeoff_runs
         WHERE tenant_id = :tenant AND id = :run_id
    """), {"tenant": tenant, "run_id": run_id})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="TAKEOFF_RUN_NOT_FOUND")
    if row["status"] not in {"completed", "completed_with_warnings"}:
        raise HTTPException(status_code=409, detail="TAKEOFF_RUN_NOT_COMPLETE")

    quantity_count = int(await session.scalar(text("""
        SELECT count(*) FROM takeoff_quantities WHERE tenant_id = :tenant AND run_id = :run_id
    """), {"tenant": tenant, "run_id": run_id}) or 0)
    comparison_count = int(await session.scalar(text("""
        SELECT count(*) FROM takeoff_comparisons WHERE tenant_id = :tenant AND run_id = :run_id
    """), {"tenant": tenant, "run_id": run_id}) or 0)
    budget_count = int(await session.scalar(text("""
        SELECT count(*) FROM takeoff_budget_lines WHERE tenant_id = :tenant AND run_id = :run_id
    """), {"tenant": tenant, "run_id": run_id}) or 0)
    if max(quantity_count, comparison_count, budget_count) > MAX_REPORT_ROWS:
        raise HTTPException(status_code=413, detail="TAKEOFF_REPORT_ROW_LIMIT_EXCEEDED")

    quantities = (await session.execute(text("""
        SELECT global_id, express_id, entity_class, quantity_code, magnitude,
               value::text AS value, unit, method, status, evidence
          FROM takeoff_quantities
         WHERE tenant_id = :tenant AND run_id = :run_id
         ORDER BY express_id, quantity_code
    """), {"tenant": tenant, "run_id": run_id})).mappings().all()
    comparisons = (await session.execute(text("""
        SELECT global_id, express_id, quantity_code, magnitude, unit,
               qto_value::text AS qto_value, geometry_value::text AS geometry_value,
               relative_delta::text AS relative_delta, threshold::text AS threshold,
               status, reason
          FROM takeoff_comparisons
         WHERE tenant_id = :tenant AND run_id = :run_id
         ORDER BY express_id, quantity_code
    """), {"tenant": tenant, "run_id": run_id})).mappings().all()
    budget_lines = (await session.execute(text("""
        SELECT line_number, chapter, item, code, product, brand, category,
               line_type, quantity_status, price_source, country_code, currency, unit,
               work_quantity::text AS work_quantity,
               waste_fraction::text AS waste_fraction, rounding,
               purchase_quantity::text AS purchase_quantity,
               unit_price_min::text AS unit_price_min,
               unit_price_average::text AS unit_price_average,
               unit_price_max::text AS unit_price_max,
               subtotal_min::text AS subtotal_min,
               subtotal_average::text AS subtotal_average,
               subtotal_max::text AS subtotal_max, rule_expression,
               source_global_ids, price_observation_id, price_source_name,
               price_source_reference, price_observed_on, tax_treatment, price_notes
          FROM takeoff_budget_lines
         WHERE tenant_id = :tenant AND run_id = :run_id
         ORDER BY line_number
    """), {"tenant": tenant, "run_id": run_id})).mappings().all()
    run_data = dict(row)
    if isinstance(run_data["issues"], str):
        run_data["issues"] = json.loads(run_data["issues"])
    report_budget_lines = (
        [dict(item) for item in budget_lines]
        if budget_count or run_data["costing_status"] == "DIAGNOSTIC_PROPOSED"
        else None
    )

    if format == "xlsx":
        from backend.app.modules.reporting.application.takeoff_report import (
            CS05_TEMPLATE_MAX_BUDGET_LINES,
            build_takeoff_workbook,
            uses_fixed_cs05_template,
        )

        report_inventory = None
        if report_budget_lines is not None:
            if uses_fixed_cs05_template(run_data) and budget_count > CS05_TEMPLATE_MAX_BUDGET_LINES:
                raise HTTPException(status_code=422, detail="CS05_TEMPLATE_BUDGET_LINE_LIMIT_EXCEEDED")
            source = (await session.execute(text("""
                SELECT content, content_sha256, size_bytes
                  FROM twin_model_files
                 WHERE tenant_id = :tenant AND model_version_id = :model_version_id
            """), {
                "tenant": tenant,
                "model_version_id": run_data["model_version_id"],
            })).mappings().first()
            if not source or source["content"] is None:
                raise HTTPException(status_code=409, detail="TAKEOFF_SOURCE_IFC_NOT_AVAILABLE")
            if int(source["size_bytes"] or 0) > MAX_IFC_BYTES:
                raise HTTPException(status_code=413, detail="IFC_FILE_SIZE_LIMIT_EXCEEDED")
            source_content = bytes(source["content"])
            source_hash = hashlib.sha256(source_content).hexdigest()
            if (
                source_hash != str(run_data["input_sha256"]).lower()
                or source_hash != str(source["content_sha256"]).lower()
            ):
                raise HTTPException(status_code=409, detail="TAKEOFF_SOURCE_IFC_HASH_MISMATCH")
            report_inventory = await asyncio.to_thread(
                _extract_report_ifc_inventory, source_content, report_budget_lines,
            )

        content = await asyncio.to_thread(
            build_takeoff_workbook, run_data, [dict(item) for item in quantities],
            [dict(item) for item in comparisons], report_budget_lines, report_inventory,
        )
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="takeoff-{run_id}.xlsx"'},
        )

    from backend.app.modules.reporting.application.takeoff_report import build_takeoff_html

    content = await asyncio.to_thread(
        build_takeoff_html, run_data, [dict(item) for item in quantities],
        [dict(item) for item in comparisons], report_budget_lines,
    )
    return Response(
        content=content,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="takeoff-{run_id}.html"'},
    )
