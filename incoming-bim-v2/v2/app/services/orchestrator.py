"""Design generation orchestrator: analysis -> report -> DXF + memo -> DRAFT record."""
from __future__ import annotations
import uuid
from app.engine.loads import LoadSet, strength_combinations, governing_wu
from app.engine.beams import design_beam
from app.engine.columns import design_column
from app.engine.footings import design_footing
from app.engine.mep import detect_conflicts
from app.engine.dxf_export import generate_foundation_plan
from app.engine.memo import memo_json, memo_tex
from app.schemas import (DesignRequest, EngineeringReport, DesignRecord,
                         DesignStatus, LoadCombinationResult)
from app.config import get_settings


def build_report(req: DesignRequest) -> EngineeringReport:
    ls = LoadSet(D=req.loads.dead_load_kpa, L=req.loads.live_load_kpa,
                 Lr=req.loads.roof_live_kpa)
    combos = [LoadCombinationResult(combo=k, wu_kpa=round(v, 3),
                                    mu_knm=round(v * req.grid.dx_m * req.grid.dx_m / 8, 3))
              for k, v in strength_combinations(ls).items()]
    beams = [design_beam(b, ls, req.material) for b in req.beams]
    columns = [design_column(c, req.grid.floors, req.material) for c in req.columns]
    trib = req.grid.dx_m * req.grid.dy_m
    footings = [design_footing(c.id, c.axial_load_kn, trib, ls,
                               req.material.soil_bearing_kpa, req.material,
                              floors=req.grid.floors, col_m=max(map(float, c.section.split('x'))))
                for c in req.columns]
    conflicts = detect_conflicts(req.mep_risers, req.grid) if get_settings().enable_mep_collision_check else []

    warnings: list[str] = [
        "Sismo y viento NO calculados: seismic_zone no se usa en este motor",
        "Zapatas: falta verificar longitud de desarrollo, momentos y asentamientos"]
    if conflicts:
        warnings.append(f"{len(conflicts)} conflicto(s) MEP-estructura detectados")
    if any(not b.ok for b in beams):
        warnings.append("Viga(s) con utilizacion > 1.0 - aumentar seccion")
    if any(not c.ok for c in columns):
        warnings.append("Columna(s) con utilizacion > 1.0 - aumentar seccion")

    return EngineeringReport(
        project_id=str(req.project_id), code=req.code,
        combos=combos, beams=beams, columns=columns, footings=footings,
        mep_conflicts=conflicts,
        all_checks_pass=all(b.ok for b in beams) and all(c.ok for c in columns)
                        and all(f.bearing_ok for f in footings) and not conflicts,
        warnings=warnings)


def generate_design(req: DesignRequest) -> tuple[DesignRecord, bytes, bytes]:
    report = build_report(req)
    dxf = generate_foundation_plan(report, req.grid, req.mep_risers,
                                   str(req.project_id), "DRAFT")
    memo = memo_json(req, report)
    tex = memo_tex(req, report)
    rec = DesignRecord(design_id=uuid.uuid4(), project_id=req.project_id,
                       status=DesignStatus.DRAFT, report=report)
    return rec, dxf, memo + b"\n---LATEX---\n" + tex
