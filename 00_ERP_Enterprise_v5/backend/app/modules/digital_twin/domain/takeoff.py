"""Deterministic, evidence-preserving IFC quantity extraction."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from typing import Any

ENGINE_VERSION = "0.1.0"
_SI_UNITS = {
    "IfcQuantityLength": ("LENGTHUNIT", 1, "m", "length"),
    "IfcQuantityArea": ("AREAUNIT", 2, "m2", "area"),
    "IfcQuantityVolume": ("VOLUMEUNIT", 3, "m3", "volume"),
}
_VALUE_ATTRIBUTES = {
    "IfcQuantityLength": "LengthValue",
    "IfcQuantityArea": "AreaValue",
    "IfcQuantityVolume": "VolumeValue",
    "IfcQuantityCount": "CountValue",
}
# The BIM Pro exporter defines these generic values from the same triangulated mesh.
_BIMPRO_COMPARABLE_QTOS = {
    ("QTO_BIMPRO", "AREA"): "area",
    ("QTO_BIMPRO", "VOLUME"): "volume",
}
_EXCLUDED_PRODUCTS = {
    "IFCFEATUREELEMENTSUBTRACTION",
    "IFCOPENINGELEMENT",
    "IFCSPACE",
    "IFCSPATIALZONE",
    "IFCGRID",
}
_QUANTUM = Decimal("0.000001")
_QTO_GEOMETRY_THRESHOLD = Decimal("0.05")


def _decimal(value: Any) -> Decimal:
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("IFC quantity is not finite")
    return number.quantize(_QUANTUM, rounding=ROUND_HALF_EVEN)


def _quantity_code(quantity_type: str, name: str) -> str:
    if quantity_type == "IfcQuantityCount":
        return "count"
    normalized = "".join(character for character in name.casefold() if character.isalnum())
    qualifier = "net_" if normalized.startswith("net") else "gross_" if normalized.startswith("gross") else ""
    dimension = _SI_UNITS[quantity_type][3]
    return f"{qualifier}{dimension}"


def _unit_label(unit: Any, unit_type: str) -> str:
    if unit is None:
        return f"project:{unit_type}"
    if unit.is_a("IfcSIUnit"):
        prefix = getattr(unit, "Prefix", None)
        name = getattr(unit, "Name", None)
        return f"{prefix}:{name}" if prefix else str(name or unit_type)
    return str(getattr(unit, "Name", None) or unit.is_a())


def _quantities(product: Any) -> list[tuple[Any, Any]]:
    found: list[tuple[Any, Any]] = []
    for relation in getattr(product, "IsDefinedBy", ()) or ():
        if not relation.is_a("IfcRelDefinesByProperties"):
            continue
        definitions = relation.RelatingPropertyDefinition
        if not isinstance(definitions, (tuple, list)):
            definitions = (definitions,)
        for definition in definitions:
            if definition and definition.is_a("IfcElementQuantity"):
                found.extend((definition, quantity) for quantity in definition.Quantities or ())
    return found


def _to_si(model: Any, quantity: Any, quantity_type: str, value: Any) -> Decimal:
    import ifcopenshell.util.unit

    unit_type, exponent, _, _ = _SI_UNITS[quantity_type]
    project_unit = ifcopenshell.util.unit.get_project_unit(model, unit_type)
    if project_unit is None:
        raise ValueError(f"IFC project does not define {unit_type}")
    project_value = value
    explicit_unit = getattr(quantity, "Unit", None)
    if explicit_unit is not None:
        project_value = ifcopenshell.util.unit.convert_unit(value, explicit_unit, project_unit)
    scale = Decimal(str(ifcopenshell.util.unit.calculate_unit_scale(model, unit_type)))
    return _decimal(Decimal(str(project_value)) * (scale ** exponent))


def _mesh_is_closed(faces: tuple[int, ...]) -> bool:
    if not faces or len(faces) % 3:
        return False
    edges: dict[tuple[int, int], int] = {}
    for offset in range(0, len(faces), 3):
        triangle = faces[offset:offset + 3]
        if len(set(triangle)) != 3:
            return False
        for left, right in ((triangle[0], triangle[1]), (triangle[1], triangle[2]), (triangle[2], triangle[0])):
            edge = (left, right) if left < right else (right, left)
            edges[edge] = edges.get(edge, 0) + 1
    return bool(edges) and all(count == 2 for count in edges.values())


def _geometry_quantities(geometry: Any, product: Any, length_scale: Decimal) -> tuple[list[dict[str, Any]], list[str]]:
    import ifcopenshell.util.shape
    faces = tuple(int(index) for index in geometry.faces)
    if not faces or len(geometry.verts) < 9:
        raise ValueError("IFC geometry has no triangulated surface")

    area_scale = length_scale * length_scale
    area = _decimal(Decimal(str(ifcopenshell.util.shape.get_area(geometry))) * area_scale)
    records = [{
        "quantity_code": "surface_area",
        "magnitude": "area",
        "value": str(area),
        "unit": "m2",
        "method": "geometry_surface",
        "evidence": {"representation_id": int(product.Representation.id())},
    }]
    issues: list[str] = []
    if _mesh_is_closed(faces):
        volume = _decimal(
            Decimal(str(ifcopenshell.util.shape.get_volume(geometry)))
            * length_scale * length_scale * length_scale
        )
        if volume > 0:
            records.append({
                "quantity_code": "solid_volume",
                "magnitude": "volume",
                "value": str(volume),
                "unit": "m3",
                "method": "geometry_closed_solid",
                "evidence": {"representation_id": int(product.Representation.id())},
            })
        else:
            issues.append("geometry_non_positive_volume")
    else:
        issues.append("geometry_not_closed_volume_unavailable")
    return records, issues


def _geometry_fallbacks(model: Any, products: list[Any], length_scale: Decimal) -> tuple[dict[int, tuple[list[dict[str, Any]], list[str]]], dict[int, str]]:
    import ifcopenshell.geom

    if not products:
        return {}, {}
    settings = ifcopenshell.geom.settings()
    threads = max(1, min(4, os.cpu_count() or 1))
    iterator = ifcopenshell.geom.iterator(settings, model, threads, include=products)
    results: dict[int, tuple[list[dict[str, Any]], list[str]]] = {}
    failures: dict[int, str] = {}
    if not iterator.initialize():
        return {}, {int(product.id()): "geometry_iterator_empty" for product in products}
    while True:
        shape = iterator.get()
        express_id = int(shape.id)
        product = model.by_id(express_id)
        try:
            results[express_id] = _geometry_quantities(shape.geometry, product, length_scale)
        except (RuntimeError, ValueError, TypeError) as exc:
            failures[express_id] = str(exc)[:240]
        if not iterator.next():
            break
    for product in products:
        express_id = int(product.id())
        if express_id not in results and express_id not in failures:
            failures[express_id] = "geometry_not_returned_by_iterator"
    return results, failures


def run_takeoff(ifc_path: str | Path) -> dict[str, Any]:
    """Extract Qto quantities first, with geometry surface/closed-volume fallback.

    This function reports IFC evidence only. It does not infer a construction
    recipe, material cost, contractual status, or unmodeled quantity.
    """
    import ifcopenshell
    import ifcopenshell.util.unit

    source = Path(ifc_path)
    raw = source.read_bytes()
    input_sha256 = hashlib.sha256(raw).hexdigest()
    model = ifcopenshell.open(str(source))
    length_scale = Decimal(str(ifcopenshell.util.unit.calculate_unit_scale(model, "LENGTHUNIT")))

    products = [
        product for product in model.by_type("IfcProduct")
        if product.is_a().upper() not in _EXCLUDED_PRODUCTS
    ]
    global_id_counts = Counter(product.GlobalId for product in products if product.GlobalId)
    duplicate_global_ids = {
        global_id for global_id, count in global_id_counts.items() if count > 1
    }
    quantities: list[dict[str, Any]] = []
    comparisons: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []
    qto_elements: set[int] = set()
    geometry_elements: set[int] = set()
    excluded_without_guid = 0
    fallback_products: list[tuple[Any, set[str], bool, list[dict[str, Any]]]] = []

    for product in sorted(products, key=lambda item: (item.GlobalId or "", int(item.id()))):
        global_id = product.GlobalId
        express_id = int(product.id())
        if not global_id:
            excluded_without_guid += 1
            issues.append({"code": "missing_global_id", "express_id": str(express_id)})
            continue
        duplicate_guid = global_id in duplicate_global_ids
        if duplicate_guid:
            issues.append({
                "code": "duplicate_global_id",
                "global_id": global_id,
                "express_id": str(express_id),
                "occurrences": str(global_id_counts[global_id]),
            })

        element_quantities = _quantities(product)
        measured_dimensions: set[str] = set()
        comparison_requests: list[dict[str, Any]] = []
        for quantity_set, quantity in element_quantities:
            quantity_type = quantity.is_a()
            value_attribute = _VALUE_ATTRIBUTES.get(quantity_type)
            if not value_attribute:
                issues.append({"code": "unsupported_qto_type", "global_id": global_id, "quantity_type": quantity_type})
                continue
            value = getattr(quantity, value_attribute, None)
            if value is None:
                issues.append({"code": "qto_value_missing", "global_id": global_id, "quantity_type": quantity_type})
                continue
            if quantity_type == "IfcQuantityCount":
                converted = _decimal(value)
                magnitude, si_unit, dimension = "count", "count", "count"
                source_unit = "count"
            else:
                unit_type, _, si_unit, dimension = _SI_UNITS[quantity_type]
                converted = _to_si(model, quantity, quantity_type, value)
                magnitude = dimension
                source_unit = _unit_label(
                    getattr(quantity, "Unit", None)
                    or ifcopenshell.util.unit.get_project_unit(model, unit_type),
                    unit_type,
                )
            name = quantity.Name or quantity_type
            quantities.append({
                "global_id": global_id,
                "express_id": express_id,
                "entity_class": product.is_a(),
                "quantity_code": _quantity_code(quantity_type, name),
                "magnitude": magnitude,
                "value": str(converted),
                "unit": si_unit,
                "method": "qto_ifc",
                "status": "conflict" if duplicate_guid else "measured",
                "comparison_status": "not_applicable",
                "evidence": {
                    "quantity_set": quantity_set.Name,
                    "quantity_set_express_id": int(quantity_set.id()),
                    "quantity_name": name,
                    "quantity_express_id": int(quantity.id()),
                    "quantity_type": quantity_type,
                    "formula": getattr(quantity, "Formula", None),
                    "method_of_measurement": getattr(quantity_set, "MethodOfMeasurement", None),
                    "source_unit": source_unit,
                },
            })
            measured_dimensions.add(dimension)
            qto_elements.add(express_id)
            comparable_dimension = _BIMPRO_COMPARABLE_QTOS.get(
                (str(quantity_set.Name or "").upper(), str(name).upper())
            )
            if comparable_dimension:
                comparison_requests.append({
                    "quantity_row_index": len(quantities) - 1,
                    "quantity_code": quantities[-1]["quantity_code"],
                    "magnitude": comparable_dimension,
                    "value": converted,
                })

        if product.Representation and (
            not {"area", "volume"}.issubset(measured_dimensions) or comparison_requests
        ):
            fallback_products.append((product, measured_dimensions, duplicate_guid, comparison_requests))

    geometry_results, geometry_failures = _geometry_fallbacks(
        model, [item[0] for item in fallback_products], length_scale
    )
    for product, measured_dimensions, duplicate_guid, comparison_requests in fallback_products:
        global_id = product.GlobalId
        express_id = int(product.id())
        if express_id in geometry_failures:
            issues.append({
                "code": "geometry_processing_failed",
                "global_id": global_id,
                "detail": geometry_failures[express_id],
            })
            for request in comparison_requests:
                quantities[request["quantity_row_index"]]["comparison_status"] = "not_comparable"
                comparisons.append({
                    "global_id": global_id,
                    "express_id": express_id,
                    "quantity_code": request["quantity_code"],
                    "magnitude": request["magnitude"],
                    "unit": "m2" if request["magnitude"] == "area" else "m3",
                    "qto_value": str(request["value"]),
                    "geometry_value": None,
                    "relative_delta": None,
                    "threshold": str(_QTO_GEOMETRY_THRESHOLD),
                    "status": "not_comparable",
                    "reason": geometry_failures[express_id],
                })
            continue
        geometric, geometry_issues = geometry_results[express_id]
        missing_dimensions = {"area", "volume"} - measured_dimensions
        for record in geometric:
            if record["magnitude"] in missing_dimensions:
                quantities.append({
                    "global_id": global_id,
                    "express_id": express_id,
                    "entity_class": product.is_a(),
                    "status": "conflict" if duplicate_guid else "measured",
                    **record,
                })
                geometry_elements.add(express_id)
        issues.extend({"code": code, "global_id": global_id} for code in geometry_issues)
        geometry_by_magnitude = {record["magnitude"]: record for record in geometric}
        for request in comparison_requests:
            magnitude = request["magnitude"]
            qto_row = quantities[request["quantity_row_index"]]
            geometry_row = geometry_by_magnitude.get(magnitude)
            if geometry_row is None:
                qto_row["comparison_status"] = "not_comparable"
                comparisons.append({
                    "global_id": global_id,
                    "express_id": express_id,
                    "quantity_code": request["quantity_code"],
                    "magnitude": magnitude,
                    "unit": "m2" if magnitude == "area" else "m3",
                    "qto_value": str(request["value"]),
                    "geometry_value": None,
                    "relative_delta": None,
                    "threshold": str(_QTO_GEOMETRY_THRESHOLD),
                    "status": "not_comparable",
                    "reason": "geometry_measurement_unavailable",
                })
                issues.append({
                    "code": "qto_geometry_comparison_unavailable",
                    "global_id": global_id,
                    "express_id": str(express_id),
                    "quantity_code": request["quantity_code"],
                })
                continue
            qto_value = request["value"]
            geometry_value = Decimal(geometry_row["value"])
            denominator = max(abs(qto_value), Decimal("0.000001"))
            relative_delta = abs(qto_value - geometry_value) / denominator
            comparison_status = "conflict" if relative_delta > _QTO_GEOMETRY_THRESHOLD else "pass"
            qto_row["comparison_status"] = comparison_status
            if comparison_status == "conflict":
                qto_row["status"] = "conflict"
                issues.append({
                    "code": "qto_geometry_conflict",
                    "global_id": global_id,
                    "express_id": str(express_id),
                    "quantity_code": request["quantity_code"],
                    "relative_delta": str(_decimal(relative_delta)),
                })
            comparisons.append({
                "global_id": global_id,
                "express_id": express_id,
                "quantity_code": request["quantity_code"],
                "magnitude": magnitude,
                "unit": "m2" if magnitude == "area" else "m3",
                "qto_value": str(qto_value),
                "geometry_value": geometry_row["value"],
                "relative_delta": str(_decimal(relative_delta)),
                "threshold": str(_QTO_GEOMETRY_THRESHOLD),
                "status": comparison_status,
                "reason": None,
            })

    quantities.sort(key=lambda item: (item["global_id"], item["quantity_code"], item["method"]))
    comparisons.sort(key=lambda item: (item["global_id"], item["express_id"], item["quantity_code"]))
    issues.sort(key=lambda item: (item["code"], item.get("global_id", ""), item.get("express_id", "")))
    canonical = {
        "engine_version": ENGINE_VERSION,
        "input_sha256": input_sha256,
        "schema": model.schema,
        "quantities": quantities,
        "comparisons": comparisons,
        "issues": issues,
    }
    output_sha256 = hashlib.sha256(
        json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        **canonical,
        "output_sha256": output_sha256,
        "summary": {
            "products_in_scope": len(products),
            "products_with_qto": len(qto_elements),
            "products_with_geometry_fallback": len(geometry_elements),
            "products_without_global_id": excluded_without_guid,
            "products_with_duplicate_global_id": sum(
                count for count in global_id_counts.values() if count > 1
            ),
            "quantity_count": len(quantities),
            "comparison_count": len(comparisons),
            "comparison_conflict_count": sum(item["status"] == "conflict" for item in comparisons),
            "comparison_unavailable_count": sum(item["status"] == "not_comparable" for item in comparisons),
            "issue_count": len(issues),
        },
        "contract_status": "VALIDACION_PENDIENTE",
        "costing_status": "NOT_CALCULATED",
    }
