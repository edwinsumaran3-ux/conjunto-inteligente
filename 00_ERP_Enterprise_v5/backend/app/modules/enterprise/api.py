from __future__ import annotations

import base64
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from backend.app.api.deps import AuthContext, get_auth_context
from .domain import (
    BCFStore,
    ModelHistory,
    WallFamily,
    ModelRegistry,
    VibrationMonitor,
    remaining_useful_life,
    calculate_slo,
    detect_collisions,
    gas_pipe_diameter,
    grid_axes,
    levels,
    pressure_drop,
    required_diameter,
    voltage_drop_1ph,
    breaker_size,
    wall_solid,
)

router = APIRouter(prefix="/enterprise", tags=["enterprise-bim"])
history = ModelHistory()
bcf_store = BCFStore()
model_registry = ModelRegistry()
vibration_monitors: dict[str, VibrationMonitor] = {}


class WallRequest(BaseModel):
    length: float = Field(gt=0)
    height: float = Field(gt=0)
    thickness: float = Field(default=0.15, gt=0)


class CommitRequest(BaseModel):
    model: dict
    author: str = Field(min_length=1, max_length=160)
    comment: str = Field(min_length=1, max_length=1000)


class WaterRequest(BaseModel):
    flow_m3s: float = Field(gt=0)
    length_m: float = Field(gt=0)
    hf_max_m: float = Field(gt=0)


class ElectricalRequest(BaseModel):
    current_A: float = Field(gt=0)
    length_m: float = Field(ge=0)
    conductor_mm2: float = Field(gt=0)
    voltage_V: float = Field(default=120, gt=0)


class GasRequest(BaseModel):
    total_btu_h: float = Field(ge=0)
    length_ft: float = Field(ge=0)


class SLORequest(BaseModel):
    uptime_s: float = Field(ge=0)
    total_s: float = Field(gt=0)
    latencies_ms: list[float] = Field(default_factory=list)
    errors: int = Field(ge=0)
    requests: int = Field(ge=0)


class ModelCandidateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=64)
    metrics: dict


class ModelActionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=64)


@router.post("/bim/wall")
def create_wall(req: WallRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        family = WallFamily(req.length, req.height, req.thickness)
        parameters = family.regenerate()
        return {
            "tenant_id": auth.tenant_id,
            "family": "Wall",
            "parameters": parameters,
            "solid": wall_solid(req.length, req.height, req.thickness),
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/bim/grids")
def create_grids(spacing_x: float, spacing_y: float, nx: int, ny: int, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return {"tenant_id": auth.tenant_id, **grid_axes(spacing_x, spacing_y, nx, ny), "delivery_state": "DRAFT"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/bim/levels")
def create_levels(base: float = 0.0, count: int = 4, floor_height: float = 3.0, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return {"tenant_id": auth.tenant_id, "levels": levels(base, count, floor_height), "delivery_state": "DRAFT"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/bim/commit")
def commit(req: CommitRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        result = history.commit(req.model, req.author, req.comment)
        return {
            "tenant_id": auth.tenant_id,
            "persistence_status": "IN_MEMORY_ONLY",
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
            **result,
        }
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/bim/diff")
def diff(a: int, b: int, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return {"tenant_id": auth.tenant_id, **history.diff(a, b)}
    except (IndexError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/mep/water")
def water(req: WaterRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        diameter = required_diameter(req.flow_m3s, req.length_m, req.hf_max_m)
        loss = pressure_drop(req.flow_m3s, diameter, req.length_m)
        return {
            "tenant_id": auth.tenant_id,
            "analysis_type": "PRELIMINARY_HAZEN_WILLIAMS",
            "diameter_m": diameter,
            "pressure_drop_m": loss,
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/mep/electrical")
def electrical(req: ElectricalRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        drop_pct = voltage_drop_1ph(req.current_A, req.length_m, req.conductor_mm2, req.voltage_V)
        return {
            "tenant_id": auth.tenant_id,
            "analysis_type": "PRELIMINARY_CONDUCTOR_CHECK",
            "drop_pct": drop_pct,
            "acceptable_nec_3pct": drop_pct <= 3.0,
            "breaker_A": breaker_size(req.current_A * 1.25),
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/mep/gas")
def gas(req: GasRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return {
            "tenant_id": auth.tenant_id,
            "analysis_type": "PRELIMINARY_GAS_TABLE_LOOKUP",
            "pipe_diameter_nominal": gas_pipe_diameter(req.total_btu_h, req.length_ft),
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/openbim/clashes")
def clashes(elements: list[dict], auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        collisions = detect_collisions(elements)
        return {"tenant_id": auth.tenant_id, "clashes": collisions, "count": len(collisions), "delivery_state": "DRAFT"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/openbim/bcf/topic")
def bcf_topic(title: str, topic_type: str = "Clash", priority: str = "High", auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        guid = bcf_store.create_topic(title, topic_type, priority, auth.subject_id)
        return {"tenant_id": auth.tenant_id, "topic_guid": guid, "topic_status": "Open", "persistence_status": "IN_MEMORY_ONLY"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/openbim/bcf/export")
def bcf_export(auth: AuthContext = Depends(get_auth_context)) -> Response:
    content = bcf_store.export_zip()
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="coordination.bcfzip"',
                 "x-professional-validation-required": "true",
                 "x-delivery-state": "DRAFT"},
    )


@router.post("/observability/slo")
def slo(req: SLORequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        report = calculate_slo(req.uptime_s, req.total_s, req.latencies_ms, req.errors, req.requests)
        return {
            "tenant_id": auth.tenant_id,
            "availability": report.availability,
            "p95_latency_ms": report.p95_latency_ms,
            "error_rate": report.error_rate,
            "burn_rate": report.burn_rate,
            "alerts": report.alerts,
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/ai/models/candidate")
def register_model_candidate(req: ModelCandidateRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        record = model_registry.register_candidate(
            req.name,
            req.version,
            req.metrics,
            auth.tenant_id,
            auth.subject_id,
        )
        return record
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/ai/models/promote")
def promote_model(req: ModelActionRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return model_registry.promote(auth.tenant_id, req.name, req.version, auth.subject_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


@router.post("/ai/models/rollback")
def rollback_model(req: ModelActionRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return model_registry.rollback(auth.tenant_id, req.name, req.version, auth.subject_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/twin/vibration/{device_id}")
def vibration(device_id: str, sample: float, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        monitor_key = f"{auth.tenant_id}:{device_id}"
        monitor = vibration_monitors.setdefault(monitor_key, VibrationMonitor())
        return {"tenant_id": auth.tenant_id, "device_id": device_id, **monitor.push(sample)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/twin/rul")
def rul(current_mm: float, wear_rate_mm_h: float, auth: AuthContext = Depends(get_auth_context)) -> dict:
    try:
        return {
            "tenant_id": auth.tenant_id,
            "RUL_hours": remaining_useful_life(current_mm, wear_rate_mm_h),
            "analysis_type": "PRELIMINARY_MANUFACTURER_LIMIT_MODEL",
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
