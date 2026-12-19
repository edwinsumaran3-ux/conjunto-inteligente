"""Router FastAPI: POST /structural/solve. Entrada/salida JSON con validación pydantic.

Integración: `app.include_router(router)` en el servicio ERP. Añade autenticación/tenant en la
dependencia de tu app (este módulo no toca la base de datos).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import (LoadCase, Material, Member, Model, ModelError, Section, Solver, Support,
               build_combinations, envelope_member)

router = APIRouter(prefix="/structural", tags=["structural"])

Vec3 = Tuple[float, float, float]
Vec6 = Tuple[float, float, float, float, float, float]


class MaterialIn(BaseModel):
    name: str
    E: float = Field(gt=0)
    nu: float = Field(ge=-0.99, lt=0.5)
    density: float = Field(default=0.0, ge=0)


class SectionIn(BaseModel):
    name: str
    A: float = Field(gt=0)
    Iy: float = Field(gt=0)
    Iz: float = Field(gt=0)
    J: float = Field(gt=0)
    Avy: Optional[float] = Field(default=None, gt=0)
    Avz: Optional[float] = Field(default=None, gt=0)


class NodeIn(BaseModel):
    id: str
    x: float
    y: float
    z: float


class MemberIn(BaseModel):
    id: str
    ni: str
    nj: str
    material: str
    section: str
    ref_vector: Optional[Vec3] = None
    releases_i: List[str] = []
    releases_j: List[str] = []
    q_local: Vec3 = (0.0, 0.0, 0.0)
    rigid_offset_i: Vec3 = (0.0, 0.0, 0.0)
    rigid_offset_j: Vec3 = (0.0, 0.0, 0.0)


class SupportIn(BaseModel):
    node: str
    fixed: Tuple[bool, bool, bool, bool, bool, bool]


class LoadCaseIn(BaseModel):
    name: str
    role: str = Field(description="Rol NSR-10: D, F, T, L, H, Lr, G, Le, W, E")
    nodal: Dict[str, Vec6] = {}
    member_global_q: Dict[str, Vec3] = {}
    self_weight: bool = False
    gravity: Vec3 = (0.0, 0.0, -9.80665)


class SolveRequest(BaseModel):
    materials: List[MaterialIn]
    sections: List[SectionIn]
    nodes: List[NodeIn]
    members: List[MemberIn]
    supports: List[SupportIn]
    cases: List[LoadCaseIn]
    l_reduced: bool = False
    diagram_stations: int = Field(default=11, ge=2, le=201)


@router.post("/solve")
def solve(req: SolveRequest) -> dict:
    try:
        m = Model()
        for x in req.materials:
            m.add_material(Material(**x.model_dump()))
        for x in req.sections:
            m.add_section(Section(**x.model_dump()))
        for x in req.nodes:
            m.add_node(x.id, x.x, x.y, x.z)
        for x in req.members:
            d = x.model_dump()
            d["releases_i"], d["releases_j"] = tuple(d["releases_i"]), tuple(d["releases_j"])
            m.add_member(Member(**d))
        for x in req.supports:
            m.add_support(Support(x.node, x.fixed))
        solver = Solver(m)
        by_role: Dict[str, list] = {}
        elemental = []
        for c in req.cases:
            r = solver.solve_case(LoadCase(c.name, c.nodal, c.member_global_q, c.self_weight, c.gravity))
            by_role.setdefault(c.role, []).append(r)
            elemental.append(r)
        combos = build_combinations(by_role, l_reduced=req.l_reduced)
    except ModelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "units": m.units,
        "disclaimer": "Resultados de análisis lineal de primer orden; requieren revisión y firma de ingeniero responsable.",
        "cases": [
            {
                "name": r.name,
                "displacements": {n: r.u[i].tolist() for i, n in enumerate(r.node_ids)},
                "reactions": {n: r.reactions[i].tolist() for i, n in enumerate(r.node_ids) if r.reactions[i].any()},
                "equilibrium": solver.equilibrium_residual(r),
            }
            for r in elemental
        ],
        "envelopes": {
            mid: envelope_member(solver, combos, mid, req.diagram_stations) for mid in m.members
        }
        if combos
        else {},
        "combinations": [r.name for r in combos],
    }
