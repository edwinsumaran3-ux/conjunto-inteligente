from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CONVERTER_VERSION = "2.7.1"
FACTORS_TO_METERS = {
    "m": 1.0,
    "mm": 0.001,
    "cm": 0.01,
    "in": 0.0254,
}


def new_review(content: bytes, filename: str) -> dict:
    return {
        "source": {
            "filename": filename,
            "sha256": hashlib.sha256(content).hexdigest(),
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "converter_version": CONVERTER_VERSION,
        },
        "findings": [],
        "summary": {
            "entities_read": 0,
            "elements_created": 0,
        },
        "openings": {
            "detected": 0,
            "cut": 0,
            "pending": 0,
        },
        "wall_thicknesses_m": [],
        "verifications": {},
        "professional_responsibilities": {
            "architect": "PENDIENTE",
            "structural": "PENDIENTE",
            "mep": "PENDIENTE",
        },
        "approval": None,
    }


def add_finding(
    review: dict,
    finding_id: str,
    rule: str,
    severity: str,
    affected: dict,
    description: str,
    evidence: dict,
    action: str,
    previous: Any,
    new: Any,
    final_status: str,
) -> dict:
    if not finding_id or not rule or not description:
        raise ValueError("El hallazgo requiere id, regla y descripción.")
    if not isinstance(affected, dict) or not isinstance(evidence, dict):
        raise ValueError("El hallazgo requiere afectado y evidencia estructurados.")
    if severity not in {"BLOQUEANTE", "ALTA", "MEDIA", "INFO"}:
        raise ValueError("Severidad de hallazgo no válida.")
    if action not in {
        "CORREGIDO_AUTOMATICO",
        "ASUMIDO_REQUIERE_CONFIRMACION",
        "EXCLUIDO",
        "SIN_ACCION",
    }:
        raise ValueError("Acción de hallazgo no válida.")
    if final_status not in {"RESUELTO", "PENDIENTE"}:
        raise ValueError("Estado final de hallazgo no válido.")
    finding = {
        "id": finding_id,
        "rule": rule,
        "severity": severity,
        "affected": affected,
        "description": description,
        "evidence": evidence,
        "action": action,
        "previous": previous,
        "new": new,
        "final_status": final_status,
    }
    review["findings"].append(finding)
    return finding


def review_scale(
    doc: Any,
    review: dict,
    preflight_report: dict | None = None,
    unit_override: str = "header",
    selection_mode: str = "declared",
) -> dict:
    raw = int(doc.header.get("$INSUNITS", 0) or 0)
    header_factors = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
    declared = header_factors.get(raw)
    analysis = (preflight_report or {}).get("unit_analysis", {})
    recommended_unit = analysis.get("recommended_unit")
    if selection_mode == "automatic":
        effective_unit = recommended_unit or "header"
    elif selection_mode == "declared":
        effective_unit = "header"
    else:
        effective_unit = unit_override

    final_factor = FACTORS_TO_METERS.get(effective_unit, declared or 1.0)
    if effective_unit == "header":
        final_factor = declared or 1.0
    score = analysis.get("scale_evidence", {})
    confidence = score.get("confidence", "BAJA")
    evidence_source = score.get("source", "INSUNITS")
    scale_assumption = (
        effective_unit != "header"
        and (declared is None or not math.isclose(final_factor, declared, abs_tol=1e-9))
    )
    insufficient_evidence = confidence == "BAJA"
    if scale_assumption:
        severity = "ALTA"
        status = "PENDIENTE"
        action = "ASUMIDO_REQUIERE_CONFIRMACION"
        source = evidence_source
    elif declared is None or insufficient_evidence:
        severity = "BLOQUEANTE" if declared is None else "MEDIA"
        status = "PENDIENTE"
        action = "ASUMIDO_REQUIERE_CONFIRMACION"
        source = "INSUNITS" if declared is not None else "fallback 1.0"
    else:
        severity = "INFO"
        status = "RESUELTO"
        action = "SIN_ACCION"
        source = evidence_source

    add_finding(
        review,
        "SCALE-001",
        "scale",
        severity,
        {"entity": "DXF header and dimensions", "layer": None, "handle": None},
        "Unidad aparente o escala declarada requiere revisión.",
        {"declared_factor": declared, "chosen_factor": final_factor, "source": source,
         "evidence": score, "confidence": confidence},
        action,
        declared,
        final_factor,
        status,
    )
    return {
        "factor": final_factor,
        "source": source,
        "confidence": confidence,
        "unit_override": effective_unit,
    }


def review_preflight(preflight_report: dict, review: dict) -> None:
    ambiguous_layers = preflight_report.get("layer_analysis", {}).get(
        "ambiguous_layer_names", [],
    )
    if ambiguous_layers:
        add_finding(
            review,
            "CLASSIFICATION-001",
            "classification",
            "ALTA",
            {"entity": "DXF layers", "layer": None, "handle": None},
            "Hay capas con semántica ambigua; las entidades no confirmadas requieren revisión.",
            {
                "layers": ambiguous_layers[:100],
                "ambiguous_entity_count": preflight_report.get(
                    "layer_analysis", {},
                ).get("ambiguous_entity_count", 0),
            },
            "EXCLUIDO",
            ambiguous_layers,
            None,
            "PENDIENTE",
        )

    duplicates = preflight_report.get("geometry_analysis", {}).get(
        "duplicate_geometry_groups", [],
    )
    if duplicates:
        add_finding(
            review,
            "GEOMETRY-DUPLICATES-001",
            "geometry",
            "MEDIA",
            {"entity": "DXF duplicate geometry", "layer": None, "handle": None},
            "Se detectaron entidades geométricas duplicadas que pueden duplicar cantidades.",
            {"groups": duplicates[:100]},
            "SIN_ACCION",
            len(duplicates),
            len(duplicates),
            "PENDIENTE",
        )


def review_geometry(stats: dict, review: dict) -> None:
    for index, item in enumerate(stats.get("geometry_over_100m_excluded", [])):
        add_finding(
            review,
            f"GEOMETRY-FAR-{item.get('handle') or index}",
            "geometry distance",
            "MEDIA",
            {"entity": item.get("name"), "layer": None, "handle": item.get("handle")},
            "La geometría estaba a más de 100 m de la envolvente de muros y se excluyó.",
            {"distance_m": item.get("distance_m")},
            "EXCLUIDO",
            "DXF geometry",
            None,
            "PENDIENTE",
        )


def review_walls(
    doc: Any,
    recs: list,
    review: dict,
    stats: dict | None = None,
) -> dict:
    wall_recs = [rec for rec in recs if getattr(rec, "ifc_class", None) == "IfcWall"]
    thicknesses = []
    assumed_walls_by_handle = {}
    for rec in wall_recs:
        wall_data = getattr(rec, "psets", {}).get("BIMPro_Wall", {})
        source_data = getattr(rec, "psets", {}).get("BIMPro_Source", {})
        if wall_data.get("ThicknessSource") == "DEFAULT_ASSUMPTION":
            handle = source_data.get("Handle") or getattr(rec, "handle", None)
            assumed_walls_by_handle[str(handle)] = {
                "handle": handle,
                "thickness_m": wall_data.get("Thickness_m"),
            }
            continue
        if source_data.get("DimensionStatus") == "ASSUMED_DEFAULT_THICKNESS_AND_LEVEL_HEIGHT":
            handle = source_data.get("Handle") or getattr(rec, "handle", None)
            assumed_walls_by_handle[str(handle)] = {
                "handle": handle,
                "thickness_m": wall_data.get("Thickness_m"),
            }
            continue
        measured = wall_data.get("Thickness_m")
        if isinstance(measured, (int, float)) and 0.08 <= measured <= 0.45:
            thicknesses.append(round(float(measured), 3))
            continue
        verts = getattr(rec, "verts", [])
        if len(verts) >= 4:
            xs = [point[0] for point in verts]
            ys = [point[1] for point in verts]
            dx, dy = max(xs) - min(xs), max(ys) - min(ys)
            thickness = min(dx, dy) if min(dx, dy) > 1e-6 else 0.0
            if 0.08 <= thickness <= 0.45:
                thicknesses.append(round(thickness, 3))
    review["wall_thicknesses_m"] = thicknesses
    assumed_walls = list(assumed_walls_by_handle.values())
    review["assumed_wall_thicknesses"] = assumed_walls
    if thicknesses:
        counts = {value: thicknesses.count(value) for value in set(thicknesses)}
        frequent = min(counts, key=lambda value: (-counts[value], value))
        evidence = {
            "minimum_m": min(thicknesses),
            "maximum_m": max(thicknesses),
            "most_frequent_m": frequent,
        }
    else:
        evidence = {"minimum_m": None, "maximum_m": None, "most_frequent_m": None}
    has_wall_geometry = bool(wall_recs)
    add_finding(
        review, "WALL-001", "wall pairing",
        "INFO" if has_wall_geometry else "MEDIA",
        {"entity": "wall records", "layer": None, "handle": None},
        (
            "Se identificó geometría de muro para conversión."
            if has_wall_geometry
            else "No se identificó geometría de muro convertible."
        ),
        {**evidence, "measured_wall_count": len(thicknesses)},
        "SIN_ACCION" if has_wall_geometry else "ASUMIDO_REQUIERE_CONFIRMACION",
        None,
        evidence,
        "RESUELTO" if has_wall_geometry else "PENDIENTE",
    )
    if assumed_walls:
        add_finding(
            review,
            "WALL-THICKNESS-ASSUMED",
            "wall thickness",
            "MEDIA",
            {"entity": "closed 2D wall network", "layer": None, "handle": None},
            "Se generaron muros desde un contorno 2D usando espesor supuesto de 0,12 m.",
            {
                "wall_count": len(assumed_walls),
                "walls": assumed_walls[:500],
                "truncated": len(assumed_walls) > 500,
            },
            "ASUMIDO_REQUIERE_CONFIRMACION",
            None,
            [item["thickness_m"] for item in assumed_walls],
            "PENDIENTE",
        )
    for row in (stats or {}).get("unpaired_2d_wall_lines", []):
        add_finding(
            review,
            f"WALL-UNPAIRED-{row.get('handle') or 'UNKNOWN'}",
            "wall pairing",
            "MEDIA",
            {"entity": "LINE", "layer": row.get("layer"), "handle": row.get("handle")},
            "Línea de muro 2D sin pareja paralela válida; se excluyó del IFC.",
            {"reason": "UNPAIRED_2D_WALL_LINE"},
            "EXCLUIDO",
            "DXF wall line",
            None,
            "PENDIENTE",
        )
    return evidence


def review_openings(recs: list, stats: dict, review: dict) -> dict:
    openings = [record for record in recs if getattr(record, "ifc_class", None) in {"IfcDoor", "IfcWindow"}]
    detected = int(stats.get("wall_openings_detected_count", len(openings)))
    cut_count = int(stats.get("wall_openings_cut_count", 0))
    unapplied = (
        stats.get("wall_openings_unapplied", [])
        + stats.get("unattached_windows_excluded_records", [])
    )
    review_required = stats.get("wall_openings_review_required", [])
    pending_handles = {
        str(item.get("handle") or f"UNKNOWN-{index}")
        for index, item in enumerate(unapplied + review_required)
    }
    review_handles = {
        str(item.get("handle") or f"UNKNOWN-{index}")
        for index, item in enumerate(review_required)
    }
    cut_handles = set(stats.get("wall_openings_cut_handles", []))
    pending = len(pending_handles)
    cut = max(0, cut_count - len(review_handles & cut_handles))
    review["openings"] = {
        "detected": detected,
        "cut": cut,
        "pending": pending,
    }
    if detected != cut + pending:
        add_finding(
            review, "OPENING-CLOSE-001", "opening closure", "BLOQUEANTE",
            {"entity": "openings", "layer": None, "handle": None},
            "Las aberturas detectadas no cierran entre cortadas y pendientes.",
            {"detected": detected, "cut": cut, "pending": pending},
            "SIN_ACCION", detected, cut + pending, "PENDIENTE",
        )
    for index, item in enumerate(unapplied):
        add_finding(
            review, f"OPENING-EXCLUDED-{item.get('handle') or index}",
            "opening association", "ALTA",
            {"entity": item.get("name"), "layer": None, "handle": item.get("handle")},
            "La abertura no pudo asociarse de forma inequívoca a un muro.",
            {"reason": item.get("reason")},
            "EXCLUIDO", "opening", None, "PENDIENTE",
        )
    for index, item in enumerate(review_required):
        reason = item.get("reason")
        add_finding(
            review,
            f"OPENING-REVIEW-{item.get('handle') or index}",
            "opening association",
            "MEDIA" if reason != "AMBIGUOUS_MULTIPLE_WALLS" else "ALTA",
            {"entity": item.get("name"), "layer": None, "handle": item.get("handle")},
            "La abertura fue asociada automáticamente y requiere confirmación profesional.",
            {"reason": reason, "wall_handle": item.get("wall_handle")},
            "ASUMIDO_REQUIERE_CONFIRMACION",
            "unconfirmed wall association",
            item.get("wall_handle"),
            "PENDIENTE",
        )
    return review["openings"]


def review_levels(storeys: list, review: dict) -> dict:
    elevations = sorted(float(getattr(storey, "elev", getattr(storey, "Elevation", 0.0)))
                        for storey in storeys)
    if len(elevations) <= 1:
        add_finding(
            review, "LEVEL-001", "levels", "MEDIA",
            {"entity": "DXF", "layer": None, "handle": None},
            "No existe evidencia suficiente para separar niveles.",
            {"level_count": len(elevations)},
            "ASUMIDO_REQUIERE_CONFIRMACION", None, elevations, "PENDIENTE",
        )
    assumed = [
        {
            "name": getattr(storey, "name", ""),
            "elevation_m": float(getattr(storey, "elev", getattr(storey, "Elevation", 0.0))),
            "source": getattr(storey, "source", "UNSPECIFIED"),
        }
        for storey in storeys
        if getattr(storey, "source", "UNSPECIFIED") not in {
            "DXF_LEVEL_ELEVATION",
            "DXF_DECLARED",
        }
    ]
    if assumed:
        add_finding(
            review, "LEVEL-002", "levels", "MEDIA",
            {"entity": "DXF storeys", "layer": None, "handle": None},
            "Una o más elevaciones de nivel fueron asumidas, no declaradas en el DXF.",
            {"assumed_levels": assumed},
            "ASUMIDO_REQUIERE_CONFIRMACION",
            None,
            assumed,
            "PENDIENTE",
        )
    return {"elevations": elevations, "assumed_levels": assumed}


def review_invented_elements(recs: list, review: dict) -> dict:
    generated = []
    for rec in recs:
        source = getattr(rec, "psets", {}).get("BIMPro_Source", {})
        origin = getattr(rec, "origin", "") or source.get("Origin") or (
            "GENERATED" if source.get("DXFEntity") == "GENERATED" else "DXF"
        )
        if origin == "GENERATED":
            generated.append(rec)
            add_finding(
                review, f"GENERATED-{getattr(rec, 'handle', 'UNKNOWN')}",
                "invented elements", "ALTA",
                {"entity": getattr(rec, "name", ""), "layer": "AUTO_COMPLETION",
                 "handle": getattr(rec, "handle", "")},
                "El elemento fue generado por auto-completado, no existe en el DXF.",
                {"origin": "GENERATED"},
                "EXCLUIDO", None, getattr(rec, "name", ""), "PENDIENTE",
            )
    review["generated_element_count"] = len(generated)
    return {"generated_count": len(generated)}


def review_ifc_file(
    ifc_path: str,
    review: dict,
    recs: list | None = None,
    storeys: list | None = None,
    official_requested: bool = False,
) -> dict:
    import ifcopenshell
    import ifcopenshell.util.placement

    checks = {
        "ifc_opens": "not-run",
        "ifc4_schema": "not-run",
        "unique_global_ids": "not-run",
        "elements_contained_in_storeys": "not-run",
        "door_window_opening_relations": "not-run",
        "ifc_class_counts": "not-run",
        "maximum_height_matches_levels": "not-run",
        "no_generated_elements_for_official": "not-run",
    }
    try:
        model = ifcopenshell.open(ifc_path)
    except (OSError, RuntimeError, ValueError, UnicodeDecodeError):
        checks["ifc_opens"] = "fail"
        review["verifications"].update(checks)
        return checks

    checks["ifc_opens"] = "pass"
    checks["ifc4_schema"] = "pass" if model.schema == "IFC4" else "fail"
    roots = model.by_type("IfcRoot")
    global_ids = [getattr(root, "GlobalId", None) for root in roots]
    checks["unique_global_ids"] = (
        "pass"
        if all(global_ids) and len(global_ids) == len(set(global_ids))
        else "fail"
    )

    contained_ids = {
        element.id()
        for relation in model.by_type("IfcRelContainedInSpatialStructure")
        for element in relation.RelatedElements
    }
    spatial_elements = model.by_type("IfcElement")
    spaces = model.by_type("IfcSpace")
    aggregated_space_ids = {
        child.id()
        for relation in model.by_type("IfcRelAggregates")
        if relation.RelatingObject and relation.RelatingObject.is_a("IfcBuildingStorey")
        for child in relation.RelatedObjects
    }
    checks["elements_contained_in_storeys"] = (
        "pass"
        if all(element.id() in contained_ids for element in spatial_elements)
        and all(space.id() in aggregated_space_ids for space in spaces)
        else "fail"
    )

    opening_by_id = {opening.id(): opening for opening in model.by_type("IfcOpeningElement")}
    void_relations = model.by_type("IfcRelVoidsElement")
    fill_relations = model.by_type("IfcRelFillsElement")
    valid_openings = True
    for opening in opening_by_id.values():
        voids = [
            relation for relation in void_relations
            if relation.RelatedOpeningElement == opening
            and relation.RelatingBuildingElement
            and relation.RelatingBuildingElement.is_a("IfcWall")
        ]
        fillings = [
            relation for relation in fill_relations
            if relation.RelatingOpeningElement == opening
            and relation.RelatedBuildingElement
            and relation.RelatedBuildingElement.is_a() in {"IfcDoor", "IfcWindow"}
        ]
        if len(voids) != 1 or len(fillings) != 1:
            valid_openings = False
    for filling in model.by_type("IfcDoor") + model.by_type("IfcWindow"):
        fills = [
            relation for relation in fill_relations
            if relation.RelatedBuildingElement == filling
        ]
        if len(fills) != 1 or fills[0].RelatingOpeningElement.id() not in opening_by_id:
            valid_openings = False
    checks["door_window_opening_relations"] = "pass" if valid_openings else "fail"

    expected_counts = Counter(getattr(record, "ifc_class", "") for record in (recs or []))
    expected_counts.pop("", None)
    if recs is not None:
        actual_counts = {
            ifc_class: len(model.by_type(ifc_class))
            for ifc_class in expected_counts
        }
        review["ifc_class_counts"] = {
            "expected": dict(expected_counts),
            "actual": actual_counts,
        }
        checks["ifc_class_counts"] = (
            "pass" if all(
                actual_counts[ifc_class] == count
                for ifc_class, count in expected_counts.items()
            ) else "fail"
        )

    level_evidence = [
        storey for storey in (storeys or [])
        if getattr(storey, "source", "") in {
            "DXF_LEVEL_ELEVATION",
            "DXF_DECLARED",
            "TEXT_LABEL_HEIGHT_ASSUMPTION",
            "TEXT_LABEL_POSITION",
            "SINGLE_LEVEL_ASSUMPTION",
        }
    ]
    active_levels = [
        storey for storey in level_evidence
        if math.isfinite(float(getattr(storey, "top", 0.0)))
        and 1.5 <= float(storey.top) - float(storey.elev) <= 10.0
    ]
    if active_levels and (
        len(active_levels) >= 2
        or (
            len(active_levels) == 1
            and len(storeys or []) == 1
        )
    ):
        expected_height = max(float(storey.top) for storey in active_levels)
        world_z = []
        for product in model.by_type("IfcProduct"):
            if not getattr(product, "Representation", None):
                continue
            placement = (
                ifcopenshell.util.placement.get_local_placement(product.ObjectPlacement)
                if getattr(product, "ObjectPlacement", None) else None
            )
            z_translation = float(placement[2][3]) if placement is not None else 0.0
            for representation in product.Representation.Representations:
                for item in representation.Items:
                    coord_list = getattr(getattr(item, "Coordinates", None), "CoordList", ())
                    world_z.extend(
                        float(coord[2]) + z_translation for coord in coord_list
                    )
        if world_z:
            actual_height = max(world_z)
            review["ifc_height"] = {
                "expected_max_m": expected_height,
                "actual_max_m": actual_height,
                "tolerance_m": 0.05,
                "expected_source": (
                    "MULTI_LEVEL_ELEVATION_EVIDENCE"
                    if len(active_levels) >= 2
                    else getattr(active_levels[0], "source", "SINGLE_LEVEL_ASSUMPTION")
                ),
            }
            checks["maximum_height_matches_levels"] = (
                "pass" if abs(actual_height - expected_height) <= 0.05 else "fail"
            )

    generated_count = int(review.get("generated_element_count", 0))
    if official_requested:
        checks["no_generated_elements_for_official"] = (
            "pass" if generated_count == 0 else "fail"
        )
    elif generated_count == 0:
        checks["no_generated_elements_for_official"] = "pass"

    review["ifc_sha256"] = hashlib.sha256(Path(ifc_path).read_bytes()).hexdigest()
    review["verifications"].update(checks)
    return checks


def evaluate_gate(review: dict) -> dict:
    findings = review["findings"]
    pending_findings = [
        item for item in findings if item["final_status"] == "PENDIENTE"
    ]
    failures = any(status in {"fail", "not-run", "blocked"}
                   for status in review["verifications"].values())
    approval = review.get("approval")
    if approval:
        if (
            approval.get("ifc_sha256") != review.get("ifc_sha256")
            or approval.get("report_version") != review["source"]["converter_version"]
            or (
                "report_sha256" in review
                and approval.get("report_sha256") != review["report_sha256"]
            )
        ):
            approval = None
            review["approval"] = None
    accepted_finding_ids = {
        decision.get("finding_id")
        for decision in (approval or {}).get("decisions", [])
        if (
            isinstance(decision, dict)
            and decision.get("decision") == "ACCEPT_AS_IS"
        )
    }
    unresolved_pending = [
        finding for finding in pending_findings
        if finding.get("id") not in accepted_finding_ids
    ]
    blocking_findings = any(
        item.get("severity") == "BLOQUEANTE"
        and item.get("final_status") == "PENDIENTE"
        for item in findings
    )

    if review.get("blocked") or blocking_findings:
        state = "BLOQUEADO"
    elif not review["verifications"]:
        state = "BORRADOR"
    elif failures:
        state = "BORRADOR"
    elif unresolved_pending:
        state = "BORRADOR"
    elif approval:
        state = "OFICIAL"
    else:
        state = "LISTO_PARA_REVISION"
    return {
        "state": state,
        "pending_findings": len(unresolved_pending),
        "requires_professional_review": state != "OFICIAL",
        "control_ready": state == "OFICIAL",
    }


def build_report(review: dict) -> dict:
    gate = evaluate_gate(review)
    return {
        "header": review["source"],
        "gate": gate,
        "summary": review.get("summary", {}),
        "openings": review["openings"],
        "wall_thicknesses_m": review.get("wall_thicknesses_m", []),
        "assumed_wall_thicknesses": review.get("assumed_wall_thicknesses", []),
        "findings": review["findings"],
        "verifications": review["verifications"],
        "ifc_class_counts": review.get("ifc_class_counts", {}),
        "ifc_height": review.get("ifc_height"),
        "ifc_sha256": review.get("ifc_sha256"),
        "assumptions": [
            item for item in review["findings"]
            if item["action"] == "ASUMIDO_REQUIERE_CONFIRMACION"
        ],
        "professional_responsibilities": review.get(
            "professional_responsibilities",
            {"architect": "PENDIENTE", "structural": "PENDIENTE", "mep": "PENDIENTE"},
        ),
        "approval": review["approval"],
    }


def sign_report(report: dict, key: str) -> str:
    if not key:
        raise ValueError("Se requiere la clave interna para firmar el informe.")
    canonical = json.dumps(
        report,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def verify_report_signature(report: dict, key: str) -> bool:
    signature = report.get("review_hmac")
    if not isinstance(signature, str) or not key:
        return False
    unsigned_report = {name: value for name, value in report.items() if name != "review_hmac"}
    expected = sign_report(unsigned_report, key)
    return hmac.compare_digest(signature, expected)


def build_markdown_report(review: dict) -> str:
    report = build_report(review)
    header = report["header"]
    gate = report["gate"]
    lines = [
        "# Informe de conversión DXF a IFC",
        "",
        f"- Archivo: `{header['filename']}`",
        f"- SHA-256: `{header['sha256']}`",
        f"- Fecha: `{header['generated_at_utc']}`",
        f"- Versión: `{header['converter_version']}`",
        f"- Estado: **{gate['state']}**",
        f"- Entidades leídas: {report['summary'].get('entities_read', 0)}",
        f"- Elementos creados: {report['summary'].get('elements_created', 0)}",
        "",
        "## Muros",
        f"- Espesores medidos: {report['wall_thicknesses_m'] or 'Ninguno'}",
        f"- Muros con espesor supuesto: {len(report['assumed_wall_thicknesses'])}",
        "",
        "## Aberturas",
        f"- Detectadas: {review['openings']['detected']}",
        f"- Cortadas: {review['openings']['cut']}",
        f"- Pendientes: {review['openings']['pending']}",
        "",
        "## Hallazgos",
        "| Falta o falla | Medida tomada | Pendiente |",
        "|---|---|---|",
    ]
    for finding in review["findings"]:
        pending = "Sí" if finding["final_status"] == "PENDIENTE" else "No"
        evidence = str(finding["evidence"]).replace("|", "\\|")
        description = finding["description"].replace("|", "\\|")
        lines.append(
            f"| {description} | {evidence} | {pending} |"
        )
    lines.extend(["", "## Verificación IFC"])
    for name, status in review["verifications"].items():
        lines.append(f"- {name}: `{status}`")
    if not review["verifications"]:
        lines.append("- No ejecutada")
    if report["ifc_height"]:
        height = report["ifc_height"]
        lines.extend([
            "",
            "## Altura IFC",
            f"- Esperada: {height['expected_max_m']:.3f} m",
            f"- Medida: {height['actual_max_m']:.3f} m",
            f"- Tolerancia: {height['tolerance_m']:.3f} m",
            f"- Fuente de altura esperada: `{height['expected_source']}`",
        ])
    if report["ifc_class_counts"]:
        lines.extend(["", "## Conteo por clase IFC"])
        for ifc_class, expected in report["ifc_class_counts"].get("expected", {}).items():
            actual = report["ifc_class_counts"].get("actual", {}).get(ifc_class)
            lines.append(f"- {ifc_class}: esperado {expected}, IFC {actual}")
    lines.extend(["", "## Suposiciones que requieren confirmación"])
    assumptions = report["assumptions"]
    if assumptions:
        lines.extend(
            f"- {item['id']}: {item['description']}" for item in assumptions
        )
    else:
        lines.append("- Ninguna registrada.")
    lines.extend(["", "## Responsables profesionales pendientes"])
    for role, status in report["professional_responsibilities"].items():
        lines.append(f"- {role}: `{status}`")
    return "\n".join(lines) + "\n"


def create_human_approval(
    approval_path: str,
    who: str,
    report_version: str,
    ifc_content: bytes,
    report_sha256: str,
    decisions: list[dict] | None = None,
) -> dict:
    if not who or not who.strip():
        raise ValueError("Se requiere el nombre del aprobador.")
    if not report_version or not report_version.strip():
        raise ValueError("Se requiere la versión del informe aprobado.")
    if not isinstance(ifc_content, bytes) or not ifc_content:
        raise ValueError("Se requiere el contenido del IFC aprobado.")
    if not re.fullmatch(r"[0-9a-f]{64}", report_sha256 or ""):
        raise ValueError("El hash del informe aprobado no es válido.")
    ifc_hash = hashlib.sha256(ifc_content).hexdigest()
    approval = {
        "who": who.strip(),
        "when_utc": datetime.now(timezone.utc).isoformat(),
        "report_version": report_version,
        "ifc_sha256": ifc_hash,
        "report_sha256": report_sha256,
        "decisions": decisions or [],
        "state": "OFICIAL",
    }
    target = Path(approval_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(approval, ensure_ascii=False, indent=2).encode("utf-8")
    with tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=".approval-",
        suffix=".tmp",
        dir=target.parent,
        delete=False,
    ) as temporary:
        temporary.write(serialized)
        temporary.flush()
        os.fsync(temporary.fileno())
        temporary_path = Path(temporary.name)
    try:
        os.replace(temporary_path, target)
    except OSError:
        temporary_path.unlink(missing_ok=True)
        raise
    return approval

