import hashlib
import json
import os
import pathlib
import tempfile
from collections import Counter

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.util.element
import pytest

from backend.app.modules.digital_twin.domain.takeoff import run_takeoff

ROOT = pathlib.Path(__file__).resolve().parents[5]
PLATFORM_DEMO = ROOT / "frontend" / "bim" / "public" / "torre_demo.ifc"


def test_platform_demo_uses_geometric_fallback_without_claiming_cost_or_contractual_status():
    result = run_takeoff(PLATFORM_DEMO)

    assert result["input_sha256"] == hashlib.sha256(PLATFORM_DEMO.read_bytes()).hexdigest()
    assert result["summary"]["products_in_scope"] > 0
    assert result["summary"]["products_with_geometry_fallback"] > 0
    assert any(item["method"] == "geometry_surface" for item in result["quantities"])
    assert result["contract_status"] == "VALIDACION_PENDIENTE"
    assert result["costing_status"] == "NOT_CALCULATED"
    assert result["output_sha256"] == run_takeoff(PLATFORM_DEMO)["output_sha256"]


def test_bimpro_qto_geometry_delta_over_five_percent_is_a_conflict():
    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcProject", name="Project")
    units = [
        ifcopenshell.api.run("unit.add_si_unit", file=model, unit_type=unit_type)
        for unit_type in ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")
    ]
    ifcopenshell.api.run("unit.assign_unit", file=model, units=units)
    model_context = ifcopenshell.api.run("context.add_context", file=model, context_type="Model")
    body_context = ifcopenshell.api.run(
        "context.add_context", file=model, context_type="Model",
        context_identifier="Body", target_view="MODEL_VIEW", parent=model_context,
    )
    site = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcSite", name="Site")
    building = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcBuilding", name="Building")
    storey = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcBuildingStorey", name="Level 1")
    for child, parent in ((site, project), (building, site), (storey, building)):
        ifcopenshell.api.run("aggregate.assign_object", file=model, products=[child], relating_object=parent)
    wall = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcWall", name="Test wall")
    representation = ifcopenshell.api.run(
        "geometry.add_wall_representation", file=model, context=body_context,
        length=2.0, height=2.5, thickness=0.2,
    )
    ifcopenshell.api.run("geometry.assign_representation", file=model, product=wall, representation=representation)
    ifcopenshell.api.run("spatial.assign_container", file=model, products=[wall], relating_structure=storey)
    qto = ifcopenshell.api.run("pset.add_qto", file=model, product=wall, name="Qto_BIMPro")
    ifcopenshell.api.run(
        "pset.edit_qto", file=model, qto=qto,
        properties={"Length": 2.0, "Area": 9.2, "Volume": 1.0},
    )

    with tempfile.TemporaryDirectory() as directory:
        path = pathlib.Path(directory) / "qto-conflict.ifc"
        model.write(str(path))
        result = run_takeoff(path)

    area = next(row for row in result["comparisons"] if row["magnitude"] == "area")
    volume = next(row for row in result["comparisons"] if row["magnitude"] == "volume")
    assert area["status"] == "conflict"
    assert area["relative_delta"] == "0.282609"
    assert volume["status"] == "pass"
    assert result["summary"]["comparison_conflict_count"] == 1
    assert result["contract_status"] == "VALIDACION_PENDIENTE"


def test_platform_generated_cs05_ifc_inventory_is_diagnostic_not_a_contractual_golden():
    source = os.environ.get("TAKEOFF_PLATFORM_IFC")
    if not source:
        pytest.skip("set TAKEOFF_PLATFORM_IFC to the generated BIM Pro IFC for this smoke test")
    path = pathlib.Path(source)
    manifest_path = pathlib.Path(__file__).parent / "fixtures" / "cs05_reference_inventory.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = manifest["platform_generated_ifc"]
    model = ifcopenshell.open(str(path))
    products = [item for item in model.by_type("IfcProduct") if item.Representation]
    qto_count = sum(bool(ifcopenshell.util.element.get_psets(item, qtos_only=True)) for item in products)
    global_ids = Counter(item.GlobalId for item in model.by_type("IfcRoot") if item.GlobalId)
    duplicate_occurrences = sum(count for count in global_ids.values() if count > 1)

    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"]
    assert model.schema == expected["schema"]
    assert len(products) == expected["products_with_representation"]
    assert qto_count == expected["products_with_qto"]
    assert sum(count > 1 for count in global_ids.values()) == expected["duplicate_global_id_values"]
    assert duplicate_occurrences == expected["products_with_duplicate_global_id"]


def test_original_cs05_ifc_is_a_diagnostic_geometry_input_not_a_golden():
    source = os.environ.get("TAKEOFF_CS05_SOURCE_IFC")
    if not source:
        pytest.skip("set TAKEOFF_CS05_SOURCE_IFC to the incomplete source IFC for diagnostic validation")
    path = pathlib.Path(source)
    result = run_takeoff(path)
    expected = json.loads(
        (pathlib.Path(__file__).parent / "fixtures" / "cs05_reference_inventory.json").read_text(encoding="utf-8")
    )["source_ifc"]

    assert result["input_sha256"] == expected["sha256"]
    assert result["summary"]["products_in_scope"] == expected["takeoff_products_in_scope"]
    assert result["summary"]["products_with_qto"] == 0
    assert result["summary"]["products_with_geometry_fallback"] == expected["geometry_fallback_products"]
    assert result["summary"]["issue_count"] == expected["geometry_warning_count"]
    assert result["costing_status"] == "NOT_CALCULATED"
    assert result["contract_status"] == "VALIDACION_PENDIENTE"
