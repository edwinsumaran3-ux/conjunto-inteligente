import base64
from io import BytesIO
import json
import re
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from backend.app.modules.reporting.application.construction_report_agent import (
    ConstructionReportModelNotFound,
    _build_bim_quantities,
    _build_material_budget,
    build_construction_report,
    render_construction_report_html,
    render_construction_report_xlsx,
)
from backend.app.modules.reporting.application.construction_presentation import (
    build_construction_presentation,
    render_interactive_proposal_html,
)


def _result(rows=()):
    result = MagicMock()
    result.mappings.return_value.all.return_value = list(rows)
    return result


def _session_for_report(model_id):
    session = MagicMock()
    session.execute = AsyncMock(side_effect=[
        _result([{
            "id": model_id,
            "model_key": '=<script>alert("x")</script>',
            "version": "v1",
            "source_format": "IFC4",
            "lifecycle_status": "ACTIVE",
            "document_ref": None,
            "metadata": {},
            "created_at": "2026-12-11T12:00:00+00:00",
            "entity_count": 8,
            "space_count": 2,
            "assigned_material_count": 1,
            "not_applicable_count": 1,
        }]),
        _result([{
            "global_id": "slab-1",
            "name": "Losa entrepiso",
            "properties": {
                "Pset_BIMPro_Construction.SystemType": "STRUCTURAL_CONCRETE_INTERFLOOR_SLAB",
                "Pset_BIMPro_Construction.FootprintArea_m2": 71.398,
                "Pset_BIMPro_Construction.Thickness_m": 0.15,
            },
        }]),
        _result([{"model_version_id": model_id, "entity_type": "IFCWALL", "entity_count": 8}]),
        _result([{"model_version_id": model_id, "status": "PASS", "result_count": 3}]),
        _result([{
            "model_key": '=<script>alert("x")</script>',
            "version": "v1",
            "element_global_id": "global-wall-1",
            "not_applicable": False,
            "selection_note": None,
            "selected_at": "2026-12-11T12:00:00+00:00",
            "material_code": "CONC-01",
            "material_name": "Concreto",
            "material_brand_reference": "Marca resistente",
            "material_category": "estructura",
            "material_unit": "m3",
            "quote_currency": "COP",
            "quote_unit_price": "100",
            "quote_source_type": "SUPPLIER_QUOTE",
            "quote_source_name": "Proveedor",
            "quote_observed_on": "2026-12-10",
            "quote_valid_until": None,
            "quote_tax_treatment": "UNKNOWN",
        }]),
        _result([{
            "code": "CONC-01",
            "name": "Concreto",
            "brand_reference": "Marca resistente",
            "category": "estructura",
            "unit": "m3",
            "country_code": "CO",
            "currency": "COP",
            "unit_price": "100",
            "source_reference": "catalogo.xlsx | Colombia | fila 5",
            "notes": "Mínimo=80 Promedio=100 Máximo=120; periodo reportado=2026-12",
            "source_type": "SUPPLIER_QUOTE",
            "source_name": "Proveedor",
            "observed_on": "2026-12-10",
            "valid_until": None,
            "tax_treatment": "UNKNOWN",
        }]),
        _result([{
            "sku": "MAT-01",
            "name": "Material de prueba",
            "unit": "kg",
            "active": True,
            "stock_quantity": "12.5",
            "stock_updated_at": None,
        }]),
        _result([{
            "direction": "AP",
            "currency": "COP",
            "lifecycle_status": "VALIDATED",
            "document_count": 1,
            "subtotal": "100",
            "tax_amount": "19",
            "total_amount": "119",
            "balance_amount": "119",
        }]),
        _result([{
            "direction": "DISBURSEMENT",
            "currency": "COP",
            "status": "POSTED",
            "payment_count": 1,
            "amount": "119",
        }]),
        _result([{"status": "completed", "order_count": 1, "reported_cost_cop": "50"}]),
    ])
    return session


@pytest.mark.asyncio
async def test_report_is_tenant_scoped_and_marks_unavailable_cost_attribution():
    tenant_id, model_id = uuid4(), uuid4()
    session = _session_for_report(str(model_id))

    report = await build_construction_report(session, tenant_id, model_id)

    assert report["scope"] == "modelo_bim"
    assert report["summary"]["ifc_entity_count"] == 8
    assert report["summary"]["material_assignment_count"] == 1
    assert report["data_quality"]["financials_are_project_attributed"] is False
    assert report["data_quality"]["stages_are_configured"] is False
    assert any("etapa" in gap["area"].lower() for gap in report["data_quality"]["data_gaps"])
    sql_calls = [str(call.args[0]) for call in session.execute.await_args_list]
    assert len(sql_calls) == 10
    assert report["bim_quantities"][0]["volume_m3"] == "10.70970"
    assert all(":tenant_id" in statement for statement in sql_calls)
    assert all(call.args[1]["tenant_id"] == tenant_id for call in session.execute.await_args_list)


@pytest.mark.asyncio
async def test_unknown_model_is_rejected_without_querying_other_tenant_sources():
    tenant_id, model_id = uuid4(), uuid4()
    session = MagicMock()
    session.execute = AsyncMock(return_value=_result())

    with pytest.raises(ConstructionReportModelNotFound):
        await build_construction_report(session, tenant_id, model_id)

    session.execute.assert_awaited_once()


def test_presentation_classifies_only_physical_ifc_type_prefixes():
    report = {
        "models": [{
            "id": "model-id",
            "model_key": "cs_05-converted-dxf-ifc",
            "version": "v1",
            "metadata": {},
        }],
        "entity_types": [
            {"entity_type": "IFCPRODUCTDEFINITIONSHAPE", "entity_count": 2360},
            {"entity_type": "IFCAXIS2PLACEMENT3D", "entity_count": 2378},
            {"entity_type": "IFCWALL", "entity_count": 165},
            {"entity_type": "IFCDUCTSEGMENT", "entity_count": 5},
            {"entity_type": "IFCAIRTERMINAL", "entity_count": 2},
        ],
        "materials": [],
        "summary": {
            "ifc_entity_count": 4910,
            "material_assignment_count": 0,
        },
        "generated_at": "2026-12-11T22:43:27+00:00",
    }

    with patch(
        "backend.app.modules.reporting.application.construction_presentation.render_construction_report_xlsx",
        return_value=b"xlsx",
    ):
        proposal = build_construction_presentation(report)

    systems = proposal["slides"][6]["cards"]
    assert systems[0]["body"] == "165 elementos de tipos IFC reconocidos"
    assert systems[3]["body"] == "7 elementos de tipos IFC reconocidos"
    assert proposal["slides"][3]["items"][3].startswith("Registros IFC totales")
    assert "selecciones de material registradas en la plataforma" in proposal["slides"][7]["summary"]


def test_slab_budget_uses_compatible_quantity_and_only_counts_current_supplier_quotes():
    from datetime import date, timedelta

    properties = {
        "Pset_BIMPro_Construction.SystemType": "ACCESSIBLE_WATERPROOFED_ROOF_SLAB",
        "Pset_BIMPro_Construction.FootprintArea_m2": 78.223,
        "Pset_BIMPro_Construction.Thickness_m": 0.15,
    }
    quantities = _build_bim_quantities([{
        "global_id": "roof-1",
        "name": "Azotea",
        "properties": properties,
    }])
    assert quantities[0]["volume_m3"] == "11.73345"

    quote = {
        "model_key": "cs-05",
        "version": "v2",
        "element_global_id": "roof-1",
        "element_name": "Azotea",
        "not_applicable": False,
        "ifc_properties": properties,
        "material_code": "CONC",
        "material_name": "Concreto",
        "material_unit": "m3",
        "quote_currency": "COP",
        "quote_unit_price": "500000",
        "quote_source_type": "SUPPLIER_QUOTE",
        "quote_source_name": "Proveedor",
        "quote_observed_on": date.today().isoformat(),
        "quote_valid_until": (date.today() + timedelta(days=3)).isoformat(),
    }
    budget = _build_material_budget([quote])
    assert budget["lines"][0]["quantity"] == "11.73345"
    assert budget["priced_subtotal_by_currency"]["COP"] == "5866725.00000"
    assert budget["lines"][0]["status"] == "COTIZACION_VIGENTE_PENDIENTE_DE_APROBACION"

    expired_budget = _build_material_budget([
        {**quote, "quote_valid_until": (date.today() - timedelta(days=1)).isoformat()}
    ])
    assert expired_budget["priced_subtotal_by_currency"] == {}
    assert expired_budget["lines"][0]["status"] == "COTIZACION_VENCIDA"


@pytest.mark.asyncio
async def test_html_and_excel_exports_escape_text_and_leave_stage_costs_blank():
    tenant_id, model_id = uuid4(), uuid4()
    report = await build_construction_report(
        _session_for_report(str(model_id)),
        tenant_id,
        model_id,
    )

    html = render_interactive_proposal_html(report)
    assert '=\\u003cscript\\u003e' in html
    assert "scroll-snap-type" in html
    assert "prefers-reduced-motion" in html
    assert "WhatsApp" in html
    assert "Guardar PDF" in html
    payload_match = re.search(
        r'<script id="proposal-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert payload_match is not None
    proposal = json.loads(payload_match.group(1))
    assert len(proposal["slides"]) == 25
    assert proposal["slides"][0]["h"].startswith("=")
    embedded_xlsx = base64.b64decode(proposal["anexos"]["xlsx_base64"])
    assert load_workbook(BytesIO(embedded_xlsx), read_only=True).sheetnames
    details_html = render_construction_report_html(report)
    assert "<script>alert" not in details_html
    assert "Metrados BIM de losas" in details_html
    assert "Presupuesto preliminar de materiales BIM" in details_html
    assert "&lt;script&gt;" in details_html
    assert "Registros IFC totales" in details_html
    assert "Selecciones de material en plataforma" in details_html
    assert "Catálogo de precios de referencia" in details_html
    assert "Marca resistente" in details_html
    assert "No observado en 2027" in details_html

    workbook = load_workbook(BytesIO(render_construction_report_xlsx(report)), data_only=False)
    assert {
        "Resumen", "Presupuesto", "APU", "Etapas y costos", "Cronograma",
        "Flujo de caja", "Curva S", "Supuestos", "Fuentes de precios",
        "Mano de obra", "Maquinaria", "Suministros", "Materiales y precios",
        "Inventario", "Finanzas tenant", "Metrados y costo BIM",
        "Catálogo de precios", "Escenarios 2026-2027",
    } <= set(workbook.sheetnames)
    assert workbook["Presupuesto"]["D2"].value is None
    assert workbook["Presupuesto"]["E2"].value.startswith("=")
    assert workbook["Presupuesto"]["L2"].value.startswith("=")
    assert len(workbook["Presupuesto"].tables) == 1
    assert workbook["Presupuesto"].auto_filter.ref is None
    assert workbook["Metrados y costo BIM"].auto_filter.ref == (
        workbook["Metrados y costo BIM"].calculate_dimension()
    )
    assert workbook["Resumen"]["A8"].value == "Registros IFC totales"
    assert workbook["Resumen"]["A10"].value == "Selecciones de material en plataforma"
    assert "Supuestos!$B$5" in workbook["APU"]["H2"].value
    assert workbook["Cronograma"]["D2"].value.startswith("=")
    assert workbook["Curva S"]["B2"].value.startswith("=")
    assert workbook["Modelos BIM"]["B2"].value.startswith("'=")
    assert workbook["Catálogo de precios"]["C2"].value == "Marca resistente"
    assert workbook["Catálogo de precios"]["G2"].value == 80
    assert workbook["Catálogo de precios"]["H2"].value == 100
    assert workbook["Catálogo de precios"]["I2"].value == 120
    assert len(workbook["Resumen"]._charts) == 2
    assert len(workbook["Presupuesto"]._charts) == 1
    assert len(workbook["Curva S"]._charts) == 1
    assert len(workbook["Presupuesto"].data_validations.dataValidation) == 1
    no_price_report = {**report, "materials": []}
    no_price_workbook = load_workbook(
        BytesIO(render_construction_report_xlsx(no_price_report)),
        data_only=False,
    )
    assert no_price_workbook["Supuestos"]["B6"].value == "[POR CONFIRMAR]"
