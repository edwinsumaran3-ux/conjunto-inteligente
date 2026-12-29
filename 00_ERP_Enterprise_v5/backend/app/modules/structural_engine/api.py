from __future__ import annotations

import hashlib
import json
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from backend.app.api.deps import AuthContext, get_auth_context
from .bim_structural import (
    LoadCase,
    Material,
    Member,
    MechanismError,
    Model,
    ModelError,
    Section,
    Solver,
    Support,
    build_combinations,
    envelope_member,
)
from .bim_structural.opensees_backend import OpenSeesBackend
from .bim_structural.verification import run_verification_benchmarks

router = APIRouter(prefix="/structural", tags=["structural-engine"])

Vec3 = Tuple[float, float, float]
Vec6 = Tuple[float, float, float, float, float, float]


class MaterialIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    E: float = Field(gt=0)
    nu: float = Field(ge=-0.99, lt=0.5)
    density: float = Field(default=0.0, ge=0)


class SectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    A: float = Field(gt=0)
    Iy: float = Field(gt=0)
    Iz: float = Field(gt=0)
    J: float = Field(gt=0)
    Avy: Optional[float] = Field(default=None, gt=0)
    Avz: Optional[float] = Field(default=None, gt=0)


class NodeIn(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    x: float
    y: float
    z: float


class MemberIn(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    ni: str
    nj: str
    material: str
    section: str
    ref_vector: Optional[Vec3] = None
    releases_i: List[str] = Field(default_factory=list)
    releases_j: List[str] = Field(default_factory=list)
    q_local: Vec3 = (0.0, 0.0, 0.0)
    rigid_offset_i: Vec3 = (0.0, 0.0, 0.0)
    rigid_offset_j: Vec3 = (0.0, 0.0, 0.0)


class SupportIn(BaseModel):
    node: str
    fixed: Tuple[bool, bool, bool, bool, bool, bool]


class LoadCaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(description="NSR-10 role: D, F, T, L, H, Lr, G, Le, W, E")
    nodal: Dict[str, Vec6] = Field(default_factory=dict)
    member_global_q: Dict[str, Vec3] = Field(default_factory=dict)
    self_weight: bool = False
    gravity: Vec3 = (0.0, 0.0, -9.80665)


class SolveRequest(BaseModel):
    project_id: Optional[str] = Field(default=None, max_length=180)
    materials: List[MaterialIn]
    sections: List[SectionIn]
    nodes: List[NodeIn]
    members: List[MemberIn]
    supports: List[SupportIn]
    cases: List[LoadCaseIn]
    l_reduced: bool = False
    diagram_stations: int = Field(default=11, ge=2, le=201)
    p_delta: bool = False
    modal_modes: int = Field(default=0, ge=0, le=100)
    opensees_crosscheck: bool = False

    @model_validator(mode="after")
    def reject_unverified_live_load_reduction(self):
        if self.l_reduced:
            raise ValueError(
                "Live-load reduction is disabled: this API does not validate occupancy, "
                "parking/public-assembly exclusions, or L0 <= 4.8 kN/m2."
            )
        return self


class SteelTensionRequest(BaseModel):
    fy_MPa: float = Field(gt=0)
    fu_MPa: float = Field(gt=0)
    Ag_mm2: float = Field(gt=0)
    LRFD: bool = True


class ConcreteBeamRequest(BaseModel):
    b_mm: float = Field(gt=0)
    h_mm: float = Field(gt=0)
    d_mm: float = Field(gt=0)
    As_mm2: float = Field(gt=0)
    fc_MPa: float = Field(gt=0)
    fy_MPa: float = Field(gt=0)


class FootingRequest(BaseModel):
    P_kN: float = Field(gt=0)
    qa_kPa: float = Field(gt=0)


@router.post("/solve")
def solve(
    req: SolveRequest,
    response: Response,
    auth: AuthContext = Depends(get_auth_context),
) -> dict:
    try:
        model = Model()
        for item in req.materials:
            model.add_material(Material(**item.model_dump()))
        for item in req.sections:
            model.add_section(Section(**item.model_dump()))
        for item in req.nodes:
            model.add_node(item.id, item.x, item.y, item.z)
        for item in req.members:
            data = item.model_dump()
            data["releases_i"] = tuple(data["releases_i"])
            data["releases_j"] = tuple(data["releases_j"])
            model.add_member(Member(**data))
        for item in req.supports:
            model.add_support(Support(item.node, item.fixed))

        solver = Solver(model, p_delta=req.p_delta)
        by_role: Dict[str, list] = {}
        elemental = []
        for item in req.cases:
            result = solver.solve_case(LoadCase(
                item.name,
                item.nodal,
                item.member_global_q,
                item.self_weight,
                item.gravity,
            ))
            by_role.setdefault(item.role, []).append(result)
            elemental.append(result)

        combos = build_combinations(by_role, l_reduced=req.l_reduced)
        if "D" not in by_role:
            raise ValueError("Se requiere al menos un caso de carga muerta D para formar combinaciones NSR-10.")
        missing_roles = sorted(set(("D", "F", "T", "L", "H", "Lr", "G", "Le", "W", "E")) - set(by_role))
        opensees_crosschecks = []
        if req.opensees_crosscheck:
            try:
                crosscheck_solver = OpenSeesBackend(model)
                for item in req.cases:
                    opensees_case = LoadCase(
                        item.name,
                        item.nodal,
                        item.member_global_q,
                        item.self_weight,
                        item.gravity,
                    )
                    result = crosscheck_solver.solve_static(
                        opensees_case,
                        nonlinear=req.p_delta,
                    )
                    opensees_crosschecks.append({
                        "name": item.name,
                        "backend": result.backend,
                        "converged": result.converged,
                        "displacements": result.displacements,
                        "reactions": result.reactions,
                        "warnings": list(result.warnings),
                    })
            except (ModelError, RuntimeError, ImportError) as exc:
                opensees_crosschecks.append({
                    "name": "*",
                    "backend": "openseespy",
                    "converged": False,
                    "warnings": [str(exc)],
                })
        payload = {
            "tenant_id": auth.tenant_id,
            "project_id": req.project_id,
            "units": model.units,
            "solver": solver.provenance(),
            "analysis_type": (
                "P_DELTA_PRELIMINARY_LINEARIZED"
                if req.p_delta
                else "FIRST_ORDER_LINEAR_ELASTIC_PRELIMINARY"
            ),
            "professional_validation_required": True,
            "professional_validation_status": "PENDING_PROFESSIONAL_VALIDATION",
            "delivery_state": "DRAFT",
            "disclaimer": (
                "Análisis lineal preliminar. No constituye cálculo certificado ni aprobación "
                "estructural; requiere revisión y firma del profesional competente."
            ),
            "stability_checked": solver.stability_checked,
            "advanced_analysis": {
                "p_delta": req.p_delta,
                "timoshenko": any(
                    (item.Avy is not None or item.Avz is not None)
                    for item in req.sections
                ),
                "modal": solver.modal_analysis(req.modal_modes) if req.modal_modes else None,
                "opensees_crosscheck": opensees_crosschecks,
            },
            "cases": [
                {
                    "name": result.name,
                    "displacements": {
                        node: result.u[index].tolist()
                        for index, node in enumerate(result.node_ids)
                    },
                    "reactions": {
                        node: result.reactions[index].tolist()
                        for index, node in enumerate(result.node_ids)
                        if result.reactions[index].any()
                    },
                    "equilibrium": solver.equilibrium_residual(result),
                }
                for result in elemental
            ],
            "envelopes": {
                member_id: envelope_member(solver, combos, member_id, req.diagram_stations)
                for member_id in model.members
            } if combos else {},
            "combinations": [result.name for result in combos],
            "load_case_coverage": {
                "supplied_roles": sorted(by_role),
                "roles_without_cases": missing_roles,
                "status": "REQUIRES_ENGINEER_CONFIRMATION",
                "note": (
                    "La ausencia de un caso no prueba que la acción sea cero o inaplicable. "
                    "Confirme cargas, signos, direcciones y alternativas antes de usar envolventes."
                ),
            },
        }
    except (ModelError, MechanismError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    response.headers["x-professional-validation-required"] = "true"
    response.headers["x-professional-validation-state"] = "PENDING_PROFESSIONAL_VALIDATION"
    response.headers["x-delivery-state"] = "DRAFT"
    response.headers["x-structural-result-sha256"] = hashlib.sha256(canonical).hexdigest()
    return payload


@router.get("/verification-benchmarks")
def verification_benchmarks(auth: AuthContext = Depends(get_auth_context)) -> dict:
    report = run_verification_benchmarks()
    report["tenant_id"] = auth.tenant_id
    report["professional_validation_required"] = True
    report["construction_authorized"] = False
    return report


@router.get("/capabilities")
def capabilities(auth: AuthContext = Depends(get_auth_context)) -> dict:
    return {
        "tenant_id": auth.tenant_id,
        "engine": "bim_structural",
        "analysis": "spatial-frame-first-order-linear-elastic",
        "capacity": {
            "nodes": True,
            "materials": True,
            "rectangular_sections": True,
            "circular_sections": True,
            "member_end_releases": True,
            "nodal_loads": True,
            "distributed_loads": True,
            "self_weight": True,
            "load_combinations": True,
            "member_envelopes": True,
            "mechanism_detection": True,
        },
        "not_available": [
            "certified_member_design",
            "concrete_title_c",
            "steel_title_f",
            "seismic_spectral_analysis",
            "drift_design",
            "foundations",
            "slabs_and_walls",
            "P_delta",
            "shear_deformation",
            "nonlinear_analysis",
        ],
        "professional_validation_required": True,
    }


@router.post("/preliminary/steel-tension")
def preliminary_steel_tension(req: SteelTensionRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    phi_y = 0.90 if req.LRFD else 1.0 / 1.67
    phi_u = 0.75 if req.LRFD else 1.0 / 2.0
    yield_kN = phi_y * req.fy_MPa * req.Ag_mm2 / 1000
    fracture_kN = phi_u * req.fu_MPa * req.Ag_mm2 / 1000
    return {
        "tenant_id": auth.tenant_id,
        "analysis_type": "PRELIMINARY_AISC360_TENSION",
        "tension_yield_kN": yield_kN,
        "tension_fracture_kN": fracture_kN,
        "governing_kN": min(yield_kN, fracture_kN),
        "code_reference": "AISC 360-16 Section D2",
        "professional_validation_required": True,
        "delivery_state": "DRAFT",
    }


@router.post("/preliminary/concrete-beam")
def preliminary_concrete_beam(req: ConcreteBeamRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    beta1 = 0.85 if req.fc_MPa <= 28 else max(0.65, 0.85 - 0.05 * (req.fc_MPa - 28) / 7)
    a = req.As_mm2 * req.fy_MPa / (0.85 * req.fc_MPa * req.b_mm)
    if req.d_mm <= a / 2:
        raise HTTPException(422, "La geometría produce d - a/2 <= 0")
    mn_Nmm = req.As_mm2 * req.fy_MPa * (req.d_mm - a / 2)
    rho = req.As_mm2 / (req.b_mm * req.d_mm)
    rho_bal = 0.85 * beta1 * req.fc_MPa / req.fy_MPa * (0.003 / (0.003 + req.fy_MPa / 200000))
    under_reinforced = rho <= 0.75 * rho_bal
    return {
        "tenant_id": auth.tenant_id,
        "analysis_type": "PRELIMINARY_ACI318_FLEXURE",
        "phiMn_kNm": 0.90 * mn_Nmm / 1e6,
        "rho": rho,
        "rho_max_075bal": 0.75 * rho_bal,
        "under_reinforced": under_reinforced,
        "code_reference": "ACI 318-19 Sections 9.3 and 22.2",
        "professional_validation_required": True,
        "delivery_state": "DRAFT",
    }


@router.post("/preliminary/isolated-footing")
def preliminary_isolated_footing(req: FootingRequest, auth: AuthContext = Depends(get_auth_context)) -> dict:
    import math

    area = req.P_kN / req.qa_kPa
    side = math.sqrt(area)
    return {
        "tenant_id": auth.tenant_id,
        "analysis_type": "PRELIMINARY_BEARING_FOOTING",
        "area_m2": area,
        "side_m": side,
        "recommended_depth_mm": 500,
        "bearing_ultimate_kPa": req.P_kN / area,
        "code_reference": "Preliminary NSR-10 H.3 / ACI 318-19 Section 13",
        "professional_validation_required": True,
        "delivery_state": "DRAFT",
    }
