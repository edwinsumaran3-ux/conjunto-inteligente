from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from typing import Any

import ezdxf
from ezdxf import bbox


_UNIT_FACTORS_TO_METERS = {
    1: 0.0254,
    2: 0.3048,
    3: 1609.344,
    4: 0.001,
    5: 0.01,
    6: 1.0,
    8: 0.000001,
    9: 0.000000001,
    10: 1000.0,
    11: 1609.344,
}
_UNIT_NAMES = {
    1: "inches",
    2: "feet",
    3: "miles",
    4: "millimetres",
    5: "centimetres",
    6: "metres",
    8: "micrometres",
    9: "nanometres",
    10: "kilometres",
    11: "miles",
}
_DISCIPLINE_TERMS = {
    "architecture": ("ARQ", "ARCH", "WALL", "MURO", "DOOR", "PUERTA", "WINDOW", "VENTANA"),
    "structure": ("STRUCT", "ESTRUCT", "BEAM", "VIGA", "COLUMN", "COLUM", "PILAR", "REBAR", "ACERO"),
    "mep": (
        "MEP", "ELECT", "ELEC", "SANIT", "PLUMB", "AGUA", "DRAIN", "DESAG",
        "GAS", "HVAC", "DUCT", "CLIMA", "INCEND", "FIRE", "SPRINK",
    ),
    "site": ("SITE", "SITIO", "TOPO", "TERR", "PARK", "JARDIN", "VIAL"),
}
_SEMANTIC_TERMS = {
    "IfcDoor": ("PUERTA", "DOOR", "PORTON"),
    "IfcWindow": ("VENTANA", "WINDOW", "VIDRIO", "GLASS"),
    "IfcWall": ("MURO", "PARED", "WALL"),
    "IfcColumn": ("COLUM", "COLUMN", "PILAR"),
    "IfcBeam": ("VIGA", "BEAM"),
    "IfcSlab": ("LOSA", "SLAB", "ENTREPISO", "FIRME"),
    "IfcStair": ("ESCALERA", "STAIR", "RAMP"),
    "IfcSpace": ("ESPACIO", "ESTANCIA", "AREA", "ROOM", "SPACE", "HABIT"),
    "IfcSanitaryTerminal": ("SANITARIO", "PLUMBING", "WC"),
}
_DIMENSION_PLAUSIBILITY_RANGE_M = (0.03, 100.0)
_AUTO_UNIT_MIN_DIMENSIONS = 3
_AUTO_UNIT_MIN_SCORE = 0.9
_AUTO_UNIT_MIN_SCORE_MARGIN = 0.5
_MAX_DETAIL_ROWS = 500


def _normalized_text(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", str(value or "").upper()).strip()


def _entity_block_name(entity: Any) -> str | None:
    if entity.dxftype() != "INSERT":
        return None
    try:
        return str(entity.dxf.name)
    except (AttributeError, TypeError):
        return None


def _semantic_hits(value: str) -> list[str]:
    normalized = _normalized_text(value)
    return [
        ifc_class
        for ifc_class, terms in _SEMANTIC_TERMS.items()
        if any(term in normalized for term in terms)
    ]


def _dimension_values(document: Any) -> list[dict[str, Any]]:
    values = []
    for entity in document.modelspace().query("DIMENSION"):
        try:
            measured = float(entity.get_measurement())
        except (AttributeError, TypeError, ValueError, ezdxf.DXFError):
            continue
        if not math.isfinite(measured) or measured <= 0:
            continue
        text_override = str(getattr(entity.dxf, "text", "") or "").strip()
        values.append({
            "handle": str(getattr(entity.dxf, "handle", "")),
            "layer": str(getattr(entity.dxf, "layer", "")),
            "measured_value": measured,
            "text_override": text_override or None,
        })
    return values


def _plausibility_score(values: list[float], factor: float) -> float | None:
    if not values:
        return None
    minimum, maximum = _DIMENSION_PLAUSIBILITY_RANGE_M
    plausible = sum(minimum <= abs(value * factor) <= maximum for value in values)
    return round(plausible / len(values), 4)


def _geometry_signature(entity: Any) -> tuple[Any, ...] | None:
    kind = entity.dxftype()
    layer = str(getattr(entity.dxf, "layer", "0"))
    try:
        if kind == "LINE":
            points = [tuple(round(float(value), 6) for value in point) for point in (entity.dxf.start, entity.dxf.end)]
            points.sort()
            return (kind, layer, *points)
        if kind == "LWPOLYLINE":
            points = tuple(
                (
                    round(float(x), 6),
                    round(float(y), 6),
                    round(float(start_width), 6),
                    round(float(end_width), 6),
                    round(float(bulge), 6),
                )
                for x, y, start_width, end_width, bulge in entity.get_points("xyseb")
            )
            reverse = tuple(reversed(points))
            return (kind, layer, min(points, reverse), bool(entity.closed))
        if kind == "CIRCLE":
            center = tuple(round(float(value), 6) for value in entity.dxf.center)
            return (kind, layer, center, round(float(entity.dxf.radius), 6))
        if kind == "ARC":
            center = tuple(round(float(value), 6) for value in entity.dxf.center)
            return (
                kind, layer, center, round(float(entity.dxf.radius), 6),
                round(float(entity.dxf.start_angle), 6), round(float(entity.dxf.end_angle), 6),
            )
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return None


def analyze_dxf_document(
    document: Any,
    filename: str,
    content: bytes,
) -> dict[str, Any]:
    modelspace = document.modelspace()
    entities = list(modelspace)
    source_sha256 = hashlib.sha256(content).hexdigest()
    raw_unit_code = document.header.get("$INSUNITS", 0)
    try:
        unit_code = int(raw_unit_code or 0)
    except (TypeError, ValueError):
        unit_code = 0
    header_factor = _UNIT_FACTORS_TO_METERS.get(unit_code)
    dimensions = _dimension_values(document)
    dimension_values = [row["measured_value"] for row in dimensions]

    extents = bbox.extents(modelspace)
    coordinate_bounds = None
    if extents.has_data:
        minimum = tuple(float(value) for value in extents.extmin)
        maximum = tuple(float(value) for value in extents.extmax)
        coordinate_bounds = {
            "minimum": minimum,
            "maximum": maximum,
            "size": tuple(maximum[index] - minimum[index] for index in range(3)),
        }

    unit_hypotheses = []
    candidate_factors = {
        "header": header_factor,
        "m": 1.0,
        "mm": 0.001,
    }
    for name, factor in candidate_factors.items():
        if factor is None:
            continue
        size_m = (
            tuple(value * factor for value in coordinate_bounds["size"])
            if coordinate_bounds else None
        )
        unit_hypotheses.append({
            "interpretation": name,
            "factor_to_meters": factor,
            "dimension_plausibility": _plausibility_score(dimension_values, factor),
            "drawing_extent_m": size_m,
        })

    unit_status = "HEADER_UNVERIFIED"
    unit_reason = "No hay cotas CAD utilizables para contrastar la unidad declarada."
    alternative = None
    recommended_unit = None
    recommendation_reason = None
    if len(dimension_values) >= _AUTO_UNIT_MIN_DIMENSIONS:
        metric_hypotheses = [
            row for row in unit_hypotheses
            if row["interpretation"] in {"m", "mm"}
            and row["dimension_plausibility"] is not None
        ]
        metric_hypotheses.sort(
            key=lambda row: row["dimension_plausibility"],
            reverse=True,
        )
        if len(metric_hypotheses) == 2:
            best, runner_up = metric_hypotheses
            if (
                best["dimension_plausibility"] >= _AUTO_UNIT_MIN_SCORE
                and best["dimension_plausibility"] - runner_up["dimension_plausibility"]
                >= _AUTO_UNIT_MIN_SCORE_MARGIN
            ):
                recommended_unit = best["interpretation"]
                recommendation_reason = (
                    f"Las cotas favorecen {recommended_unit}: "
                    f"plausibilidad {best['dimension_plausibility']:.0%} frente a "
                    f"{runner_up['dimension_plausibility']:.0%} para {runner_up['interpretation']}."
                )
    if header_factor is None:
        unit_status = "NEEDS_REVIEW"
        unit_reason = "El DXF no declara una unidad compatible en $INSUNITS."
    elif dimension_values:
        header_score = _plausibility_score(dimension_values, header_factor) or 0.0
        alternatives = [
            row for row in unit_hypotheses
            if row["interpretation"] != "header" and row["dimension_plausibility"] is not None
        ]
        alternatives.sort(key=lambda row: row["dimension_plausibility"], reverse=True)
        alternative = alternatives[0] if alternatives else None
        if alternative and alternative["dimension_plausibility"] >= header_score + 0.5:
            unit_status = "NEEDS_REVIEW"
            unit_reason = (
                "Las cotas del DXF son más plausibles con otra interpretación que con $INSUNITS; "
                "no se seleccionó una escala automáticamente."
            )
        else:
            unit_status = "HEADER_CONSISTENT"
            unit_reason = "Las cotas disponibles no contradicen claramente la unidad declarada."
    elif coordinate_bounds and header_factor < 1.0:
        header_extent = max(coordinate_bounds["size"]) * header_factor
        if header_extent < 1.0 and max(coordinate_bounds["size"]) >= 10.0:
            unit_status = "NEEDS_REVIEW"
            unit_reason = (
                "La extensión normalizada por $INSUNITS es menor de 1 m; "
                "se requiere cotejar una dimensión conocida."
            )

    layer_entities: dict[str, list[Any]] = defaultdict(list)
    entity_types_by_layer: dict[str, Counter[str]] = defaultdict(Counter)
    for entity in entities:
        layer = str(getattr(entity.dxf, "layer", "0"))
        layer_entities[layer].append(entity)
        entity_types_by_layer[layer][entity.dxftype()] += 1

    layers = []
    ambiguous_layers = []
    for layer, layer_rows in sorted(layer_entities.items()):
        candidates = _semantic_hits(layer)
        if "IfcDoor" in candidates and "IfcWindow" in candidates:
            status = "AMBIGUOUS"
            candidates = ["IfcDoor", "IfcWindow"]
            ambiguous_layers.append(layer)
        elif len(candidates) == 1:
            status = "PROPOSED"
        elif candidates:
            status = "AMBIGUOUS"
        else:
            status = "UNCLASSIFIED"
        layers.append({
            "name": layer[:160],
            "entity_count": len(layer_rows),
            "entity_types": dict(entity_types_by_layer[layer].most_common(20)),
            "classification_candidates": candidates,
            "classification_status": status,
        })

    ambiguous_entities = []
    duplicate_groups: dict[tuple[Any, ...], list[str]] = defaultdict(list)
    open_polylines = []
    nested_insert_count = 0
    non_unit_insert_scales = []
    for entity in entities:
        layer = str(getattr(entity.dxf, "layer", "0"))
        if layer in ambiguous_layers:
            block_name = _entity_block_name(entity)
            block_hits = _semantic_hits(block_name or "")
            if not (block_name and len(block_hits) == 1 and block_hits[0] in {"IfcDoor", "IfcWindow"}):
                ambiguous_entities.append({
                    "handle": str(getattr(entity.dxf, "handle", "")),
                    "entity_type": entity.dxftype(),
                    "layer": layer,
                    "block_name": block_name,
                    "candidates": ["IfcDoor", "IfcWindow"],
                })
        signature = _geometry_signature(entity)
        if signature is not None:
            duplicate_groups[signature].append(str(getattr(entity.dxf, "handle", "")))
        if entity.dxftype() == "LWPOLYLINE" and not entity.closed:
            open_polylines.append(str(getattr(entity.dxf, "handle", "")))
        elif entity.dxftype() == "POLYLINE" and not entity.is_closed:
            open_polylines.append(str(getattr(entity.dxf, "handle", "")))
        if entity.dxftype() == "INSERT":
            scales = tuple(float(getattr(entity.dxf, axis, 1.0)) for axis in ("xscale", "yscale", "zscale"))
            if any(not math.isclose(abs(value), 1.0, rel_tol=0.0, abs_tol=1e-6) for value in scales):
                non_unit_insert_scales.append({
                    "handle": str(getattr(entity.dxf, "handle", "")),
                    "block": str(getattr(entity.dxf, "name", "")),
                    "scale": scales,
                })

    duplicate_rows = [
        {"handles": handles, "count": len(handles)}
        for handles in duplicate_groups.values()
        if len(handles) > 1
    ]
    for block in document.blocks:
        nested_insert_count += sum(1 for entity in block if entity.dxftype() == "INSERT")

    all_layer_names = " ".join(layer_entities).upper()
    disciplines = {}
    for discipline, terms in _DISCIPLINE_TERMS.items():
        matches = [term for term in terms if term in all_layer_names]
        disciplines[discipline] = {
            "status": "EVIDENCE_FOUND" if matches else "NOT_DETECTED",
            "layer_name_matches": matches,
            "note": "La ausencia de coincidencias de nombre no demuestra que la disciplina esté ausente.",
        }

    blocking_issues = []
    if unit_status == "NEEDS_REVIEW":
        blocking_issues.append("UNIT_INTERPRETATION_NEEDS_CONFIRMATION")
    if ambiguous_layers:
        blocking_issues.append("MIXED_SEMANTIC_LAYERS_NEED_REVIEW")
    status = "NEEDS_REVIEW" if blocking_issues else "PREANALYSIS_COMPLETE"
    return {
        "report_version": "dxf-preflight-v1",
        "status": status,
        "source": {
            "filename": filename,
            "sha256": source_sha256,
            "dxf_version": document.dxfversion,
            "entity_count_modelspace": len(entities),
            "units_code": unit_code,
            "units_name": _UNIT_NAMES.get(unit_code, "unspecified_or_unsupported"),
            "coordinate_bounds": coordinate_bounds,
        },
        "unit_analysis": {
            "status": unit_status,
            "reason": unit_reason,
            "header_factor_to_meters": header_factor,
            "dimension_count": len(dimensions),
            "dimension_values_median_drawing_units": (
                sorted(dimension_values)[len(dimension_values) // 2] if dimension_values else None
            ),
            "hypotheses": unit_hypotheses,
            "recommended_unit": recommended_unit,
            "recommendation_reason": recommendation_reason,
            "reference_dimensions": dimensions[:_MAX_DETAIL_ROWS],
            "reference_dimensions_truncated": len(dimensions) > _MAX_DETAIL_ROWS,
            "alternative_hypothesis": alternative,
        },
        "geometry_analysis": {
            "entity_types": dict(Counter(entity.dxftype() for entity in entities).most_common()),
            "open_polyline_count": len(open_polylines),
            "open_polyline_handles": open_polylines[:_MAX_DETAIL_ROWS],
            "open_polyline_handles_truncated": len(open_polylines) > _MAX_DETAIL_ROWS,
            "duplicate_geometry_group_count": len(duplicate_rows),
            "duplicate_geometry_groups": duplicate_rows[:_MAX_DETAIL_ROWS],
            "duplicate_geometry_groups_truncated": len(duplicate_rows) > _MAX_DETAIL_ROWS,
            "nested_insert_count_in_block_definitions": nested_insert_count,
            "non_unit_insert_count": len(non_unit_insert_scales),
            "non_unit_inserts": non_unit_insert_scales[:_MAX_DETAIL_ROWS],
            "non_unit_inserts_truncated": len(non_unit_insert_scales) > _MAX_DETAIL_ROWS,
        },
        "layer_analysis": {
            "layers": layers[:_MAX_DETAIL_ROWS],
            "layers_truncated": len(layers) > _MAX_DETAIL_ROWS,
            "ambiguous_layer_names": ambiguous_layers,
            "ambiguous_entity_count": len(ambiguous_entities),
            "ambiguous_entities": ambiguous_entities[:_MAX_DETAIL_ROWS],
            "ambiguous_entities_truncated": len(ambiguous_entities) > _MAX_DETAIL_ROWS,
        },
        "discipline_coverage": disciplines,
        "blocking_issues": blocking_issues,
        "warnings": [
            "El preanálisis no modifica el DXF ni confirma diseño de ingeniería.",
            "La recomendación automática solo se emite si al menos tres cotas favorecen una unidad con plausibilidad mínima de 90 % y margen mínimo de 50 puntos frente a la alternativa; queda registrada para revisión.",
            "Los conteos de disciplina reflejan evidencia en nombres de capa, no una certificación de alcance.",
        ],
    }


def validate_unit_selection(
    report: dict[str, Any],
    unit_override: str,
    selection_mode: str,
) -> None:
    if unit_override not in {"header", "m", "mm"}:
        raise ValueError("La unidad seleccionada debe ser header, m o mm.")
    if selection_mode not in {"automatic", "manual", "declared"}:
        raise ValueError("El modo de selección de unidades no es válido.")

    unit_analysis = report["unit_analysis"]
    if selection_mode == "automatic":
        recommended_unit = unit_analysis.get("recommended_unit")
        if recommended_unit:
            if unit_override != recommended_unit:
                raise ValueError("La unidad automática no coincide con la recomendación del preanálisis.")
        elif unit_analysis["status"] == "NEEDS_REVIEW":
            raise ValueError("No hay evidencia suficiente para seleccionar automáticamente las unidades.")
        elif unit_override != "header":
            raise ValueError("Sin recomendación concluyente, la selección automática debe conservar $INSUNITS.")
    elif selection_mode == "declared":
        if unit_override != "header" or unit_analysis["status"] == "NEEDS_REVIEW":
            raise ValueError("La unidad declarada no puede usarse si el preanálisis detectó una contradicción.")
    elif unit_analysis["status"] == "NEEDS_REVIEW" and unit_override == "header":
        raise ValueError("La unidad declarada contradice las cotas; seleccione metros o milímetros.")
