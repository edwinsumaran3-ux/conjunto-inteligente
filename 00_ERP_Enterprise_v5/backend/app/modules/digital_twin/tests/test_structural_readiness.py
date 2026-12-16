import asyncio
from uuid import UUID

import ifcopenshell.api
import pytest
from fastapi import HTTPException

from backend.app.api.deps import AuthContext
from backend.app.modules.digital_twin.api.bim_router import structural_readiness
from backend.app.modules.digital_twin.domain.structural_readiness import analyze_structural_readiness


class _QueryResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Session:
    def __init__(self, row):
        self.row = row
        self.params = None

    async def execute(self, query, params):
        self.params = params
        return _QueryResult(self.row)


def _new_ifc():
    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    ifcopenshell.api.run(
        "root.create_entity", file=model, ifc_class="IfcProject", name="Readiness test",
    )
    return model


def test_architectural_ifc_reports_structural_categories_that_are_not_identified():
    model = _new_ifc()
    ifcopenshell.api.run(
        "root.create_entity", file=model, ifc_class="IfcWall", name="Architectural wall",
    )

    report = analyze_structural_readiness(model.to_string().encode(), "architecture.ifc")

    assert report["status"] == "PRELIMINARY_REVIEW_REQUIRED"
    assert report["inventory"]["walls"] == 1
    assert report["inventory"]["loadbearing_walls"] == 0
    assert report["inventory"]["columns"] == 0
    assert report["inventory"]["beams_and_members"] == 0
    assert "columns_not_identified" in {check["code"] for check in report["checks"]}
    assert "wall_loadbearing_status_unknown" in {check["code"] for check in report["checks"]}
    assert "No calcula ni valida capacidad estructural" in report["disclaimer"]


def test_structural_ifc_inventory_counts_supported_elements_and_metadata_coverage():
    model = _new_ifc()
    units = [
        ifcopenshell.api.run("unit.add_si_unit", file=model, unit_type=unit_type)
        for unit_type in ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")
    ]
    ifcopenshell.api.run("unit.assign_unit", file=model, units=units)
    beam = ifcopenshell.api.run(
        "root.create_entity", file=model, ifc_class="IfcBeam", name="B-01",
    )
    for ifc_class in (
        "IfcColumn", "IfcSlab", "IfcFooting", "IfcReinforcingBar",
        "IfcBuildingStorey", "IfcGrid",
    ):
        ifcopenshell.api.run("root.create_entity", file=model, ifc_class=ifc_class, name=ifc_class)
    ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcWall", name="Loadbearing wall")
    wall = model.by_type("IfcWall")[0]
    wall_common = ifcopenshell.api.run("pset.add_pset", file=model, product=wall, name="Pset_WallCommon")
    ifcopenshell.api.run(
        "pset.edit_pset", file=model, pset=wall_common, properties={"LoadBearing": True},
    )
    qto = ifcopenshell.api.run(
        "pset.add_qto", file=model, product=beam, name="Qto_BeamBaseQuantities",
    )
    ifcopenshell.api.run(
        "pset.edit_qto", file=model, qto=qto, properties={"Length": 4.0},
    )
    material = ifcopenshell.api.run("material.add_material", file=model, name="Concrete")
    ifcopenshell.api.run(
        "material.assign_material", file=model, products=[beam], material=material,
    )

    report = analyze_structural_readiness(model.to_string().encode(), "structure.ifc")

    assert report["inventory"]["beams_and_members"] == 1
    assert report["inventory"]["columns"] == 1
    assert report["inventory"]["slabs"] == 1
    assert report["inventory"]["foundations"] == 1
    assert report["inventory"]["reinforcement"] == 1
    assert report["inventory"]["loadbearing_walls"] == 1
    assert report["inventory"]["storeys"] == 1
    assert report["inventory"]["grids"] == 1
    assert report["coverage"]["elements_with_quantities"] == 1
    assert report["coverage"]["elements_with_materials"] == 1
    assert report["report_version"] == "structural-readiness-v2"
    assert report["analysis_contract"]["scope"] == "STRUCTURAL_ANALYSIS_ONLY"
    assert report["analysis_contract"]["status"] == "BLOCKED_INPUTS_NOT_PROVIDED"
    assert report["analysis_contract"]["missing_inputs_are_not_inferred"] is True
    assert report["units"]["length"]["status"] == "DECLARED"


def test_readiness_reports_missing_units_placements_loads_and_boundary_conditions():
    model = _new_ifc()
    column = ifcopenshell.api.run(
        "root.create_entity", file=model, ifc_class="IfcColumn", name="C-01",
    )
    column.GlobalId = None
    assert not getattr(column, "ObjectPlacement", None)

    report = analyze_structural_readiness(model.to_string().encode(), "missing-inputs.ifc")

    assert report["units"]["length"]["status"] == "NOT_DECLARED"
    assert report["coverage"]["elements_with_global_ids"] == 0
    assert report["coverage"]["elements_with_placements"] == 0
    assert report["analysis_contract"]["entities"]["analysis_models"] == 0
    codes = {check["code"] for check in report["checks"]}
    assert "project_units_incomplete" in codes
    assert "structural_global_ids_incomplete" in codes
    assert "structural_placements_incomplete" in codes
    assert "structural_analysis_model_not_identified" in codes
    assert "structural_loads_not_identified" in codes
    assert "boundary_conditions_not_identified" in codes


def test_empty_or_invalid_ifc_is_reported_as_input_error():
    try:
        analyze_structural_readiness(b"not an IFC model", "broken.ifc")
    except ValueError as exc:
        assert str(exc) == "El archivo no se pudo interpretar como IFC."
    else:
        raise AssertionError("Invalid IFC input must be rejected")


def test_api_endpoint_scopes_stored_ifc_to_tenant_and_returns_inventory():
    model = _new_ifc()
    ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcColumn", name="C-01")
    tenant_id = UUID("4df7d3d1-e9ea-4890-b57e-3d55addd66e5")
    session = _Session({
        "source_format": "IFC4",
        "filename": "structure.ifc",
        "content": model.to_string().encode(),
        "size_bytes": len(model.to_string().encode()),
    })

    report = asyncio.run(structural_readiness(
        UUID("a56a9e31-3bb5-43e0-97d4-ed09c7fb88e8"),
        AuthContext(str(tenant_id), str(UUID("15ce30a2-b70e-4ad9-8aa3-e47cfc691782"))),
        session,
    ))

    assert session.params["tenant"] == tenant_id
    assert report["inventory"]["columns"] == 1


def test_api_endpoint_rejects_non_ifc_source():
    session = _Session({
        "source_format": "DXF",
        "filename": "plan.dxf",
        "content": b"not applicable",
        "size_bytes": 14,
    })

    with pytest.raises(HTTPException) as error:
        asyncio.run(structural_readiness(
            UUID("a56a9e31-3bb5-43e0-97d4-ed09c7fb88e8"),
            AuthContext(
                "4df7d3d1-e9ea-4890-b57e-3d55addd66e5",
                "15ce30a2-b70e-4ad9-8aa3-e47cfc691782",
            ),
            session,
        ))

    assert error.value.status_code == 415
