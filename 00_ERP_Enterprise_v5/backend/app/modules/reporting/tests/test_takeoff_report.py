from io import BytesIO

from openpyxl import load_workbook

from backend.app.modules.reporting.application.takeoff_report import (
    build_takeoff_html,
    build_takeoff_workbook,
)


def _sample():
    run = {
        "id": "run-1",
        "model_version_id": "model-1",
        "cde_revision_id": "R1",
        "input_sha256": "a" * 64,
        "output_sha256": "b" * 64,
        "engine_version": "0.1.0",
        "ruleset_version": "ifc-budget-proposal-v1-co",
        "status": "completed_with_warnings",
        "contract_status": "VALIDACION_PENDIENTE",
        "costing_status": "DIAGNOSTIC_PROPOSED",
        "issues": [{"code": "qto_geometry_conflict", "global_id": "guid-1", "express_id": "7"}],
    }
    quantities = [{
        "global_id": "guid-1", "express_id": 7, "entity_class": "IfcWall",
        "quantity_code": "volume", "magnitude": "volume", "value": "1.25",
        "unit": "m3", "method": "qto_ifc", "status": "conflict",
        "comparison_status": "conflict", "evidence": {"quantity_name": "Volume"},
    }]
    comparisons = [{
        "global_id": "guid-1", "express_id": 7, "quantity_code": "volume",
        "magnitude": "volume", "unit": "m3", "qto_value": "1.25",
        "geometry_value": "1.0", "relative_delta": "0.2", "threshold": "0.05",
        "status": "conflict", "reason": "diferencia de cantidad",
    }]
    return run, quantities, comparisons


def test_quantity_workbook_keeps_traceable_quantities_and_formulas():
    run, quantities, comparisons = _sample()
    workbook = load_workbook(BytesIO(build_takeoff_workbook(run, quantities, comparisons)))

    assert workbook.sheetnames == ["Resumen", "Metrados", "Comparaciones", "Alertas"]
    assert workbook["Metrados"]["A2"].value == "guid-1"
    assert workbook["Comparaciones"]["J2"].value == "conflict"
    assert workbook["Alertas"]["A2"].value == "qto_geometry_conflict"


def test_html_report_contains_quantities_but_no_generic_budget():
    run, quantities, comparisons = _sample()
    html = build_takeoff_html(run, quantities, comparisons, [{"item": "Concreto", "price_source": "CATALOG"}]).decode("utf-8")

    assert "No infiere precios" in html
    assert "Presupuesto preliminar IFC" not in html
    assert "PRESUPUESTO_IFC" not in html


def test_budget_export_uses_sap_master_and_keeps_reserved_items_out_of_totals():
    run, quantities, comparisons = _sample()
    inventory = {
        "project": {"name": "Proyecto de prueba"},
        "features": [{
            "global_id": "guid-1", "express_id": 7, "entity_class": "IfcBeam",
            "name": "Viga", "budget_eligibility": "NOT_APPROVED",
            "requires_professional_review": True,
        }],
        "excluded": [],
        "spaces_without_geometry": [],
    }
    lines = [{
        "code": "CO-295", "item": "Viga inferida", "line_type": "IFC quantity - excluded pending review",
        "price_source": "NO_PRICE", "price_notes": "Falta diseño firmado", "source_global_ids": ["guid-1"],
    }]

    workbook = load_workbook(BytesIO(build_takeoff_workbook(run, quantities, comparisons, lines, inventory)))

    assert "PRESUPUESTO_IFC" not in workbook.sheetnames
    assert workbook["PROYECTO"]["B21"].value == "Proyecto de prueba"
    assert workbook["RESERVADOS"]["C4"].value == "RESERVADO"
    assert workbook["RESERVADOS"]["D4"].value == "Falta diseño firmado"
    assert workbook["RESERVADOS"]["G4"].value == 0
    assert workbook["RESERVADOS"]["H4"].value == "NO"
    assert workbook["PRESUPUESTO"]["F146"].value == "=SUM(F140:F144)"
    assert workbook["INICIO"]["B12"].value == "=SUM(B6:B10)"
