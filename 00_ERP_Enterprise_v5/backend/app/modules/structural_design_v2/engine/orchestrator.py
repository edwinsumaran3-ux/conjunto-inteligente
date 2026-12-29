"""Structural draft analysis and artifact generation."""
from __future__ import annotations

import uuid

from .beams import design_beam
from .columns import design_column
from .dxf_export import generate_foundation_plan
from .footings import design_footing
from .loads import LoadSet, strength_combinations
from .memo import memo_json, memo_tex
from .mep import detect_conflicts
from ..schemas import (
    DesignRecord,
    DesignRequest,
    DesignStatus,
    EngineeringReport,
    LoadCombinationResult,
)


def build_report(req: DesignRequest) -> EngineeringReport:
    loads = LoadSet(
        D=req.loads.dead_load_kpa,
        L=req.loads.live_load_kpa,
        Lr=req.loads.roof_live_kpa,
    )
    combinations = [
        LoadCombinationResult(
            combo=name,
            wu_kpa=round(value, 3),
            mu_knm=round(value * req.grid.dx_m * req.grid.dx_m / 8, 3),
        )
        for name, value in strength_combinations(loads).items()
    ]
    beams = [design_beam(beam, loads, req.material) for beam in req.beams]
    columns = [
        design_column(column, req.grid.floors, req.material)
        for column in req.columns
    ]
    tributary_area = req.grid.dx_m * req.grid.dy_m
    footings = [
        design_footing(
            column.id,
            column.axial_load_kn,
            tributary_area,
            loads,
            req.material.soil_bearing_kpa,
            req.material,
            floors=req.grid.floors,
            col_m=max(map(float, column.section.split("x"))),
        )
        for column in req.columns
    ]
    conflicts = detect_conflicts(req.mep_risers, req.grid)

    warnings = [
        "Perfil preliminar ACI 318-19 + ASCE 7-22; NO es una verificación NSR-10 ni de cumplimiento colombiano.",
        "Solo se publican combinaciones gravitacionales; no se reciben nieve S ni demandas W/E ni se calculan sus efectos.",
        "Sismo y viento NO calculados; seismic_zone no se usa en este motor.",
        "Columnas: no se verifican flexocompresión, esbeltez ni efectos P-Delta.",
        "Zapatas: faltan longitud de desarrollo, momentos y asentamientos.",
        "Las combinaciones y criterios deben verificarse contra la norma local vigente.",
    ]
    if conflicts:
        warnings.append(f"{len(conflicts)} conflicto(s) MEP-estructura detectados.")
    if any(not beam.ok for beam in beams):
        warnings.append("Hay vigas que no satisfacen una o más comprobaciones preliminares.")
    if any(not column.ok for column in columns):
        warnings.append("Hay columnas que no satisfacen una o más comprobaciones preliminares.")
    if any(not footing.bearing_ok for footing in footings):
        warnings.append("Hay zapatas sin solución preliminar para la capacidad indicada.")

    return EngineeringReport(
        project_id=str(req.project_id),
        code=req.code,
        combos=combinations,
        beams=beams,
        columns=columns,
        footings=footings,
        mep_conflicts=conflicts,
        all_checks_pass=(
            all(beam.ok for beam in beams)
            and all(column.ok for column in columns)
            and all(footing.bearing_ok for footing in footings)
            and not conflicts
        ),
        warnings=warnings,
    )


def generate_design(req: DesignRequest) -> tuple[DesignRecord, bytes, bytes]:
    report = build_report(req)
    dxf = generate_foundation_plan(report, req.grid, req.mep_risers, str(req.project_id), "DRAFT")
    memo = memo_json(req, report) + b"\n---LATEX---\n" + memo_tex(req, report)
    record = DesignRecord(
        design_id=uuid.uuid4(),
        project_id=req.project_id,
        status=DesignStatus.DRAFT,
        report=report,
    )
    return record, dxf, memo
