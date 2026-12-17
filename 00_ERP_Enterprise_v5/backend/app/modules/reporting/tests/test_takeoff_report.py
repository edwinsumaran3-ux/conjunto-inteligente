from io import BytesIO

from openpyxl import load_workbook
import pytest

from backend.app.modules.reporting.application.takeoff_report import (
    _cs05_price_origin,
    build_takeoff_html,
    build_takeoff_workbook,
)


def _sample():
    run = {
        "id": "00000000-0000-0000-0000-000000000001",
        "model_version_id": "00000000-0000-0000-0000-000000000002",
        "cde_revision_id": "R1",
        "input_sha256": "a" * 64,
        "output_sha256": "b" * 64,
        "engine_version": "0.1.0",
        "ruleset_version": "ifc-qto-geometry-v1",
        "status": "completed_with_warnings",
        "contract_status": "VALIDACION_PENDIENTE",
        "costing_status": "NOT_CALCULATED",
        "issues": [{"code": "qto_geometry_conflict", "global_id": "<script>", "express_id": "7"}],
    }
    quantities = [{
        "global_id": "<script>",
        "express_id": 7,
        "entity_class": "IfcWall",
        "quantity_code": "volume",
        "magnitude": "volume",
        "value": "1.250000",
        "unit": "m3",
        "method": "qto_ifc",
        "status": "conflict",
        "comparison_status": "conflict",
        "evidence": {"quantity_name": "Volume"},
    }]
    comparisons = [{
        "global_id": "<script>",
        "express_id": 7,
        "quantity_code": "volume",
        "magnitude": "volume",
        "unit": "m3",
        "qto_value": "1.250000",
        "geometry_value": "1.000000",
        "relative_delta": "0.200000",
        "threshold": "0.05",
        "status": "conflict",
        "reason": None,
    }]
    return run, quantities, comparisons


def test_xlsx_contains_traceable_quantities_comparisons_and_formulas():
    run, quantities, comparisons = _sample()

    content = build_takeoff_workbook(run, quantities, comparisons)
    workbook = load_workbook(BytesIO(content), data_only=False)

    assert workbook.sheetnames == ["Resumen", "Metrados", "Comparaciones", "Alertas"]
    assert workbook["Resumen"]["B11"].value == "VALIDACION_PENDIENTE"
    assert workbook["Metrados"]["A2"].value == "<script>"
    assert workbook["Comparaciones"]["J2"].value == "conflict"
    assert workbook["Alertas"]["A2"].value == "qto_geometry_conflict"
    formulas = [cell.value for row in workbook["Resumen"].iter_rows() for cell in row if isinstance(cell.value, str) and cell.value.startswith("=")]
    assert formulas and all("SUMIFS" in formula for formula in formulas)
    assert len(workbook["Resumen"]._charts) == 1


def test_html_report_escapes_ifc_text_and_keeps_non_contractual_gate_visible():
    run, quantities, comparisons = _sample()

    content = build_takeoff_html(run, quantities, comparisons).decode("utf-8")

    assert "VALIDACIÓN PENDIENTE" in content
    assert "&lt;script&gt;" in content
    assert "<script>" not in content
    assert "No infiere precios" in content


def test_peru_report_labels_currency_tax_and_direct_cost_scope():
    run, quantities, comparisons = _sample()
    run["costing_status"] = "DIAGNOSTIC_PROPOSED"
    run["summary"] = {
        "budget": {
            "country_code": "PE",
            "currency": "PEN",
            "ruleset_status": "proposed",
            "cost_summary_label": "Costo directo (sin indirectos ni impuesto)",
            "tax_label": "IGV no incluido",
            "unpriced_lines": 0,
            "scenarios": {
                "average": {
                    "direct": "100",
                    "administration": "0",
                    "contingency": "0",
                    "profit": "0",
                    "iva_on_profit": "0",
                    "total": "100",
                    "total_per_m2": "10",
                },
            },
        },
    }
    budget_lines = [{
        "line_number": 1,
        "chapter": "03 Estructura",
        "item": "Concreto",
        "code": "PE-295",
        "product": "Concreto",
        "price_source": "CATALOG",
        "country_code": "PE",
        "currency": "PEN",
        "unit": "m³",
        "work_quantity": "1",
        "unit_price_average": "100",
        "subtotal_average": "100",
        "tax_treatment": "INCLUDED",
    }]

    content = build_takeoff_html(run, quantities, comparisons, budget_lines).decode("utf-8")

    assert "Presupuesto preliminar Perú" in content
    assert "PEN" in content
    assert "Costo directo (sin indirectos ni impuesto)" in content
    assert "IGV no incluido" in content
    assert _cs05_price_origin(budget_lines[0]) == "CATÁLOGO · fuente no registrada (IGV incluido)"
    assert "IVA incluido" not in content


def test_generic_budget_exports_detailed_ifc_scope_coverage():
    run, quantities, comparisons = _sample()
    run["summary"] = {
        "budget": {
            "proposal_type": "IFC_QUANTITY_CATALOG_MATCH",
            "priced_subtotal_min": "80",
            "priced_subtotal_average": "100",
            "priced_subtotal_max": "120",
            "scope_complete": False,
            "scope_gaps": ["WINDOWS_NOT_MODELED", "GAS_SYSTEM_NOT_MODELED"],
            "scope_coverage": {
                "profile": "IFC_MODEL_SCOPE",
                "openings": {
                    "windows": {
                        "label": "Ventanas",
                        "status": "NOT_MODELED",
                        "element_count": 0,
                    },
                },
                "systems": {
                    "gas": {
                        "label": "Gas",
                        "status": "NOT_MODELED",
                        "system_count": 0,
                        "conceptual_system_count": 0,
                        "component_count": 0,
                        "control_ready": False,
                    },
                },
            },
        },
    }

    workbook = load_workbook(BytesIO(build_takeoff_workbook(
        run, quantities, comparisons, budget_lines=[],
    )))

    assert "Cobertura IFC" in workbook.sheetnames
    assert workbook["Presupuesto"]["A1"].value == "PRESUPUESTO PRELIMINAR IFC — costos directos"
    assert workbook["Supuestos"]["B2"].value == 0
    coverage = workbook["Cobertura IFC"]
    assert coverage["A3"].value == "Ventanas"
    assert coverage["B4"].value == "NOT_MODELED"
    assert coverage["F4"].value == "No"
    html = build_takeoff_html(run, quantities, comparisons, budget_lines=[]).decode("utf-8")
    assert "Presupuesto preliminar IFC por cantidades" in html
    assert "Costo directo tasado" in html
    assert "100" in html


def test_cs05_budget_report_contains_live_cost_formulas_and_provenance():
    run, quantities, comparisons = _sample()
    run["costing_status"] = "DIAGNOSTIC_PROPOSED"
    run["summary"] = {
        "budget": {
            "country_code": "CO",
            "currency": "COP",
            "ruleset_status": "proposed",
            "unpriced_lines": 0,
            "built_area_m2": "115.81",
            "lot_area_m2": "97.5",
            "lot_area_source": "IfcSite.Name: Lote 7.50 x 13.00",
            "built_area_breakdown_m2": {
                "planta_baja_firme": "47.06",
                "entrepiso": "68.75",
                "cochera_separada": "21.03",
            },
            "aiu_rates": {
                "administration": "0.08",
                "contingency": "0.03",
                "profit": "0.05",
                "iva": "0.19",
            },
            "scenarios": {
                "average": {
                    "direct": "100",
                    "administration": "8",
                    "contingency": "3",
                    "profit": "5",
                    "iva_on_profit": "0.95",
                    "total": "116.95",
                },
            },
            "scope_coverage": {
                "profile": "RESIDENTIAL_COLOMBIA_CONCEPTUAL",
                "openings": {
                    "doors": {"label": "Puertas", "status": "NOT_MODELED", "element_count": 0},
                    "windows": {"label": "Ventanas", "status": "MODELED", "element_count": 1},
                },
                "systems": {
                    "water": {
                        "label": "Agua potable y sanitaria",
                        "status": "CONCEPTUAL_ONLY",
                        "system_count": 1,
                        "conceptual_system_count": 1,
                        "component_count": 0,
                        "control_ready": False,
                    },
                },
            },
        },
    }
    budget_lines = [{
        "line_number": 1,
        "chapter": "03 Estructura (IFC)",
        "item": "Concreto 3000 psi",
        "code": "CO-295",
        "product": "Concreto premezclado",
        "brand": None,
        "category": "Concretos",
        "line_type": "Material",
        "price_source": "CATALOG",
        "country_code": "CO",
        "currency": "COP",
        "unit": "m³",
        "work_quantity": "1.000000",
        "waste_fraction": "0.05000000",
        "rounding": "2 decimals",
        "purchase_quantity": "1.05",
        "unit_price_min": "90",
        "unit_price_average": "100",
        "unit_price_max": "120",
        "subtotal_min": "94.5",
        "subtotal_average": "105",
        "subtotal_max": "126",
        "rule_expression": "volumen × (1 + desperdicio)",
        "source_global_ids": ["guid-1"],
        "price_observation_id": "observation-1",
        "price_source_name": "Ref. Mercado CO",
        "price_observed_on": "2026-12-01",
        "tax_treatment": "INCLUDED",
        "price_notes": "Observación de catálogo; no es una cotización contractual.",
    }]
    budget_lines.append({
        "line_number": 2,
        "chapter": "03 Estructura (IFC)",
        "item": "Mano de obra estructural",
        "code": "REF-TEST-MO",
        "product": "Complemento estimado",
        "category": "Complemento",
        "line_type": "Mano de obra",
        "price_source": "ESTIMATED",
        "unit": "m²",
        "work_quantity": "2",
        "waste_fraction": "0",
        "rounding": "2 decimals",
        "unit_price_min": "10",
        "unit_price_average": "12",
        "unit_price_max": "15",
    })

    inventory = {
        "features": [{
            "global_id": "guid-1",
            "entity_class": "IfcWall",
            "name": "Muro exterior",
            "storey": "Planta Baja",
            "material": "Ladrillo",
            "position": "exterior",
            "dx": "0.15",
            "dy": "2",
            "height": "3",
            "volume": "0.9",
            "gross_volume": "1.2",
        }, {
            "global_id": "window-guid",
            "entity_class": "IfcWindow",
            "name": "Ventana sala",
            "storey": "Planta Baja",
            "length": "1.2",
            "height": "1.0",
        }],
        "excluded": [{
            "entity_class": "IfcFurniture",
            "name": "Silla",
            "storey": "Planta Baja",
            "count": 1,
        }],
        "spaces_without_geometry": [{
            "global_id": "space-guid",
            "name": "Sala",
            "storey": "Planta Baja",
            "geometry_missing": True,
        }],
    }

    content = build_takeoff_workbook(run, quantities, comparisons, budget_lines, inventory)
    workbook = load_workbook(BytesIO(content), data_only=False)
    budget = workbook["Presupuesto"]

    assert workbook.sheetnames == [
        "Resumen", "Supuestos", "Presupuesto", "Cantidades_IFC",
        "Catalogo_usado", "Excluidos", "Alertas",
    ]
    assert budget["B5"].value == "03 Estructura (IFC)"
    assert budget["D5"].value == "CO-295"
    assert budget["K5"].value == 1
    assert budget["N5"].value.startswith("=IF(M5=")
    assert budget["S5"].value == "=N5*P5"
    assert budget["B7"].value is None
    assert workbook["Resumen"]["C28"].value.startswith("=SUMIFS")
    assert workbook["Supuestos"]["B5"].value == 0.08
    assert "dic-2026" not in workbook["Resumen"]["A2"].value
    assert workbook["Resumen"]["A5"].value == "Área construida residencial (firme PB + entrepiso), m²"
    assert workbook["Resumen"]["B5"].value == 115.81
    assert "cochera separada: 21.03 m²" in workbook["Resumen"]["B5"].comment.text
    assert workbook["Resumen"]["B6"].value == 97.5
    assert "IfcSite.Name" in workbook["Resumen"]["B6"].comment.text
    assert "1 ventanas" in workbook["Resumen"]["A10"].value
    assert "1 espacio (1 sin geometría)" in workbook["Resumen"]["A10"].value
    assert workbook["Cantidades_IFC"]["A6"].value == "Muro exterior"
    assert workbook["Cantidades_IFC"]["E6"].value == 8
    assert workbook["Cantidades_IFC"]["F6"].value == 6
    space_row = next(
        row for row in workbook["Cantidades_IFC"].iter_rows()
        if row[0].value == "Sala"
    )
    assert space_row[2].value is None
    assert space_row[3].value is None
    assert "no declara representación geométrica" in space_row[0].comment.text
    assert any(
        row[1].value == "Espacios sin geometría"
        for row in workbook["Alertas"].iter_rows()
    )
    assert workbook["Catalogo_usado"]["A5"].value == "CO-295"
    assert any(
        row[1].value == "Cobertura IFC · Agua potable y sanitaria"
        and "CONCEPTUAL_ONLY" in row[2].value
        for row in workbook["Alertas"].iter_rows()
    )
    assert workbook["Catalogo_usado"]["A6"].value is None
    assert workbook["Excluidos"]["B5"].value == "Silla"
    assert not any(
        cell.value == "Muro poniente"
        for row in workbook["Cantidades_IFC"].iter_rows()
        for cell in row
    )
    assert not any(
        cell.value == "CO-297"
        for row in workbook["Catalogo_usado"].iter_rows()
        for cell in row
    )
    assert not any(
        cell.value == "Pantalla"
        for row in workbook["Excluidos"].iter_rows()
        for cell in row
    )
    assert not any(
        cell.value == "Perú"
        for row in workbook["Alertas"].iter_rows()
        for cell in row
    )
    with pytest.raises(ValueError, match="source IFC inventory"):
        build_takeoff_workbook(run, quantities, comparisons, budget_lines)

    html = build_takeoff_html(run, quantities, comparisons, budget_lines).decode("utf-8")
    assert "Presupuesto diagnóstico CS-05" in html
    assert "VALIDACIÓN PENDIENTE" in html
    assert "guid-1" in html
    assert "Costo promedio por capítulo" in html
    assert "Cobertura BIM, puertas, ventanas y disciplinas" in html
    assert "CONCEPTUAL_ONLY" in html
