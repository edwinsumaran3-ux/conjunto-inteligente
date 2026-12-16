"""Preliminary IFC structural-discipline inventory; it does not perform engineering design."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import tempfile
from typing import Any


_REQUIRED_INVENTORY = {
    "beams_and_members": "vigas y miembros",
    "columns": "columnas",
    "slabs": "losas",
    "foundations": "cimentaciones",
    "reinforcement": "armaduras",
}


def _is_loadbearing_wall(product: Any, get_psets: Any) -> bool:
    psets = get_psets(product)
    return any(
        pset.get("LoadBearing") is True or pset.get("LoadBearing") == 1
        for name, pset in psets.items()
        if name in {"Pset_WallCommon", "Pset_WallStandardCase"}
    )


def analyze_structural_readiness(content: bytes, filename: str) -> dict[str, Any]:
    import ifcopenshell
    import ifcopenshell.util.element
    import ifcopenshell.util.unit

    if not content:
        raise ValueError("El archivo IFC está vacío.")

    with tempfile.TemporaryDirectory(prefix="ifc-structural-review-") as directory:
        path = Path(directory) / (Path(filename).name or "model.ifc")
        path.write_bytes(content)
        try:
            model = ifcopenshell.open(str(path))
        except ifcopenshell.Error as exc:
            raise ValueError("El archivo no se pudo interpretar como IFC.") from exc

    products = model.by_type("IfcProduct")
    counts = Counter(product.is_a() for product in products)
    is_type = lambda product, name: product.is_a(name)
    beams_and_members = [
        product for product in products
        if is_type(product, "IfcBeam") or is_type(product, "IfcMember")
    ]
    columns = [product for product in products if is_type(product, "IfcColumn")]
    slabs = [product for product in products if is_type(product, "IfcSlab")]
    foundations = [
        product for product in products
        if is_type(product, "IfcFooting") or is_type(product, "IfcPile")
    ]
    walls = [product for product in products if is_type(product, "IfcWall")]
    loadbearing_walls = [
        wall for wall in walls
        if _is_loadbearing_wall(wall, ifcopenshell.util.element.get_psets)
    ]
    reinforcement = [
        product for product in products
        if is_type(product, "IfcReinforcingBar") or is_type(product, "IfcReinforcingMesh")
    ]
    structural_products = list({
        product.id(): product
        for product in (
            beams_and_members + columns + slabs + foundations
            + loadbearing_walls + reinforcement
        )
    }.values())
    get_psets = ifcopenshell.util.element.get_psets
    get_materials = ifcopenshell.util.element.get_materials
    qto_count = sum(bool(get_psets(product, qtos_only=True)) for product in structural_products)
    material_count = sum(bool(get_materials(product)) for product in structural_products)
    storeys = model.by_type("IfcBuildingStorey")
    grids = model.by_type("IfcGrid")
    project = next(iter(model.by_type("IfcProject")), None)

    def project_unit(unit_type: str) -> dict[str, Any]:
        unit = ifcopenshell.util.unit.get_project_unit(model, unit_type)
        if unit is None:
            return {"status": "NOT_DECLARED", "label": None, "scale_to_si": None}
        label = unit.is_a()
        if unit.is_a("IfcSIUnit"):
            prefix = getattr(unit, "Prefix", None)
            name = getattr(unit, "Name", None)
            label = f"{prefix}:{name}" if prefix else str(name or unit.is_a())
        else:
            label = str(getattr(unit, "Name", None) or unit.is_a())
        return {
            "status": "DECLARED",
            "label": label,
            "scale_to_si": float(ifcopenshell.util.unit.calculate_unit_scale(model, unit_type)),
        }

    units = {
        "length": project_unit("LENGTHUNIT"),
        "area": project_unit("AREAUNIT"),
        "volume": project_unit("VOLUMEUNIT"),
    }

    def count_schema_type(type_name: str) -> int:
        try:
            return len(model.by_type(type_name))
        except RuntimeError:
            return 0

    analysis_entities = {
        "analysis_models": count_schema_type("IfcStructuralAnalysisModel"),
        "load_groups": count_schema_type("IfcStructuralLoadGroup"),
        "load_cases": count_schema_type("IfcStructuralLoadCase"),
        "loads": count_schema_type("IfcStructuralLoad"),
        "structural_items": count_schema_type("IfcStructuralItem"),
        "structural_connections": count_schema_type("IfcStructuralConnection"),
        "boundary_conditions": count_schema_type("IfcBoundaryCondition"),
    }

    elements_with_global_id = sum(
        bool(getattr(product, "GlobalId", None))
        for product in structural_products
    )
    elements_with_placement = sum(
        bool(getattr(product, "ObjectPlacement", None))
        for product in structural_products
    )

    inventory = {
        "beams_and_members": len(beams_and_members),
        "columns": len(columns),
        "slabs": len(slabs),
        "foundations": len(foundations),
        "walls": len(walls),
        "loadbearing_walls": len(loadbearing_walls),
        "reinforcement": len(reinforcement),
        "grids": len(grids),
        "storeys": len(storeys),
    }
    checks: list[dict[str, str]] = []

    def add_check(code: str, severity: str, title: str, evidence: str, action: str) -> None:
        checks.append({
            "code": code,
            "severity": severity,
            "title": title,
            "evidence": evidence,
            "recommended_action": action,
        })

    if not structural_products:
        add_check(
            "no_structural_elements_identified", "warning",
            "No se identificaron elementos estructurales IFC",
            "No aparecen columnas, vigas/miembros, losas, cimentaciones, armaduras ni muros declarados como portantes.",
            "Confirmar si el archivo es solo arquitectónico y solicitar el modelo o los planos de la disciplina estructural.",
        )
    for key, label in _REQUIRED_INVENTORY.items():
        if inventory[key] == 0:
            add_check(
                f"{key}_not_identified", "warning",
                f"No se identificaron {label} en el IFC",
                f"El inventario IFC contiene 0 elementos en esta categoría.",
                f"Verificar contra los planos estructurales y confirmar si esta categoría aplica al sistema del proyecto.",
            )
    if walls and not loadbearing_walls:
        add_check(
            "wall_loadbearing_status_unknown", "warning",
            "Los muros no están clasificados como portantes",
            f"Hay {len(walls)} IfcWall y ninguno declara LoadBearing=true en los conjuntos de propiedades consultados.",
            "Clasificar los muros según el modelo estructural aprobado; no inferir su función portante por geometría.",
        )
    if structural_products and not qto_count:
        add_check(
            "structural_quantities_absent", "warning",
            "No se encontraron cantidades IFC en los elementos estructurales identificados",
            f"0 de {len(structural_products)} elementos tienen conjuntos Qto detectables.",
            "Añadir o verificar Qto en el IFC, o documentar el método de metrados que se utilizará.",
        )
    if structural_products and material_count < len(structural_products):
        add_check(
            "structural_materials_incomplete", "warning",
            "Hay elementos estructurales sin material asignado",
            f"{len(structural_products) - material_count} de {len(structural_products)} elementos no tienen material IFC asociado.",
            "Completar y verificar materiales, grados y especificaciones desde la documentación del proyecto.",
        )
    if not storeys:
        add_check(
            "storeys_not_identified", "warning",
            "No se identificaron niveles IFC",
            "El modelo no contiene IfcBuildingStorey.",
            "Definir los niveles y elevaciones del proyecto antes de coordinar elementos por planta.",
        )
    if not grids:
        add_check(
            "structural_grids_not_identified", "info",
            "No se identificaron ejes IFC",
            "El modelo no contiene IfcGrid.",
            "Añadir o vincular los ejes estructurales aprobados para facilitar la coordinación de plantas.",
        )
    if any(unit["status"] == "NOT_DECLARED" for unit in units.values()):
        add_check(
            "project_units_incomplete", "warning",
            "Faltan unidades métricas declaradas en el IFC",
            "Una o más unidades de longitud, área o volumen no están asignadas al proyecto.",
            "Completar IfcUnitAssignment y confirmar la unidad de origen antes de usar cantidades o geometría.",
        )
    if structural_products and elements_with_global_id < len(structural_products):
        add_check(
            "structural_global_ids_incomplete", "warning",
            "Hay elementos estructurales sin GlobalId",
            f"{len(structural_products) - elements_with_global_id} de {len(structural_products)} elementos estructurales candidatos no tienen GlobalId.",
            "Reparar las entidades IFC o conservar una asociación externa estable antes de vincular gemelo, sensores o revisión.",
        )
    if structural_products and elements_with_placement < len(structural_products):
        add_check(
            "structural_placements_incomplete", "warning",
            "Hay elementos estructurales sin placement",
            f"{len(structural_products) - elements_with_placement} de {len(structural_products)} elementos estructurales candidatos no tienen ObjectPlacement.",
            "Completar la transformación local/global o documentar por qué la geometría se considera no posicionada.",
        )
    if analysis_entities["analysis_models"] == 0:
        add_check(
            "structural_analysis_model_not_identified", "warning",
            "No se encontró un modelo de análisis estructural IFC",
            "El IFC no contiene IfcStructuralAnalysisModel detectable.",
            "Registrar por separado el modelo aprobado, condiciones de borde, cargas y jurisdicción normativa antes de analizar.",
        )
    if analysis_entities["loads"] == 0 and analysis_entities["load_groups"] == 0:
        add_check(
            "structural_loads_not_identified", "warning",
            "No se encontraron cargas estructurales IFC",
            "El IFC no contiene grupos/casos o cargas estructurales detectables.",
            "No inferir cargas de la arquitectura; aportar cargas documentadas y aprobadas.",
        )
    if analysis_entities["boundary_conditions"] == 0:
        add_check(
            "boundary_conditions_not_identified", "warning",
            "No se encontraron condiciones de apoyo IFC",
            "El IFC no contiene IfcBoundaryCondition detectable.",
            "Definir apoyos y restricciones desde el proyecto estructural aprobado.",
        )
    if not checks:
        add_check(
            "inventory_present_engineering_review_required", "info",
            "Inventario estructural detectado; falta validación de ingeniería",
            f"Se identificaron {len(structural_products)} elementos estructurales candidatos.",
            "Contrastar secciones, materiales, cargas, análisis y detalles con los documentos firmados por el profesional responsable.",
        )

    return {
        "report_version": "structural-readiness-v2",
        "filename": Path(filename).name,
        "schema": model.schema,
        "project_name": project.Name if project and project.Name else None,
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "status": "PRELIMINARY_REVIEW_REQUIRED",
        "inventory": inventory,
        "units": units,
        "coverage": {
            "structural_element_count": len(structural_products),
            "elements_with_quantities": qto_count,
            "elements_with_materials": material_count,
            "elements_with_global_ids": elements_with_global_id,
            "elements_with_placements": elements_with_placement,
        },
        "analysis_contract": {
            "scope": "STRUCTURAL_ANALYSIS_ONLY",
            "status": "BLOCKED_INPUTS_NOT_PROVIDED",
            "entities": analysis_entities,
            "required_inputs": [
                "structural_element_sections",
                "material_properties",
                "axis_and_storey_coordinates",
                "support_conditions",
                "load_cases",
                "load_combinations",
                "jurisdiction",
                "normative_edition",
            ],
            "missing_inputs_are_not_inferred": True,
        },
        "entity_type_counts": dict(sorted(counts.items())),
        "checks": checks,
        "disclaimer": (
            "Auditoría de presencia y metadatos IFC. No calcula ni valida capacidad estructural, "
            "normativa, seguridad, armaduras ni aptitud para construcción."
        ),
    }
