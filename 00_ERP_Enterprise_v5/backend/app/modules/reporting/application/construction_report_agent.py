from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from html import escape
from io import BytesIO
import re
from typing import Any
from uuid import UUID

from openpyxl import Workbook
from openpyxl.chart import BarChart, DoughnutChart, LineChart, Reference
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.workbook.defined_name import DefinedName
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class ConstructionReportModelNotFound(Exception):
    pass


def _public_value(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _public_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_public_value(item) for item in value]
    return value


def _catalog_range(notes: Any) -> tuple[Any, Any, Any]:
    text = str(notes or "")
    values = re.findall(r"(Mínimo|Máximo|Promedio)=([0-9]+(?:[.,][0-9]+)?)", text)
    found = {name.casefold(): value.replace(",", ".") for name, value in values}
    minimum = found.get("mínimo")
    maximum = found.get("máximo")
    average = found.get("promedio")
    return minimum, average, maximum


def _slab_quantity_for_unit(properties: dict[str, Any], unit: str | None) -> Decimal | None:
    system_type = properties.get("Pset_BIMPro_Construction.SystemType")
    if system_type not in {
        "STRUCTURAL_CONCRETE_INTERFLOOR_SLAB",
        "ACCESSIBLE_WATERPROOFED_ROOF_SLAB",
    }:
        return None

    try:
        area = Decimal(str(properties["Pset_BIMPro_Construction.FootprintArea_m2"]))
        thickness = Decimal(str(properties["Pset_BIMPro_Construction.Thickness_m"]))
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None
    if area <= 0 or thickness <= 0:
        return None

    normalized_unit = (unit or "").strip().casefold().replace(" ", "")
    if normalized_unit in {"m3", "m³", "m^3"}:
        return area * thickness
    if normalized_unit in {"m2", "m²", "m^2"}:
        return area
    return None


def _build_material_budget(material_selections: list[dict[str, Any]]) -> dict[str, Any]:
    today = date.today()
    lines = []
    subtotals: dict[str, Decimal] = {}
    missing_quantity = 0
    missing_price = 0
    reference_only = 0
    for row in material_selections:
        if row.get("not_applicable") or not row.get("material_code"):
            continue

        quantity = _slab_quantity_for_unit(row.get("ifc_properties") or {}, row.get("material_unit"))
        unit = row.get("material_unit")
        quote_price = row.get("quote_unit_price")
        quote_date = row.get("quote_observed_on")
        valid_until = row.get("quote_valid_until")
        if isinstance(quote_date, str):
            quote_date = date.fromisoformat(quote_date)
        if isinstance(valid_until, str):
            valid_until = date.fromisoformat(valid_until)

        status = "METRADO_O_UNIDAD_PENDIENTE"
        line_total = None
        currency = row.get("quote_currency")
        if quantity is None:
            missing_quantity += 1
        elif quote_price is None:
            status = "COTIZACION_PENDIENTE"
            missing_price += 1
        else:
            price = Decimal(str(quote_price))
            if quote_date and quote_date > today:
                status = "FECHA_DE_COTIZACION_FUTURA"
                reference_only += 1
            elif valid_until and valid_until < today:
                status = "COTIZACION_VENCIDA"
                reference_only += 1
                line_total = quantity * price
            elif row.get("quote_source_type") != "SUPPLIER_QUOTE" or not valid_until:
                status = "REFERENCIA_NO_CONFIRMADA"
                reference_only += 1
                line_total = quantity * price
            else:
                status = "COTIZACION_VIGENTE_PENDIENTE_DE_APROBACION"
                line_total = quantity * price
                if currency:
                    subtotals[currency] = subtotals.get(currency, Decimal("0")) + line_total

        lines.append({
            "model_key": row.get("model_key"),
            "version": row.get("version"),
            "element_global_id": row.get("element_global_id"),
            "element_name": row.get("element_name"),
            "system_type": (row.get("ifc_properties") or {}).get(
                "Pset_BIMPro_Construction.SystemType"
            ),
            "material_code": row.get("material_code"),
            "material_name": row.get("material_name"),
            "material_brand_reference": row.get("material_brand_reference"),
            "unit": unit,
            "quantity": str(quantity) if quantity is not None else None,
            "unit_price": str(quote_price) if quote_price is not None else None,
            "line_total": str(line_total) if line_total is not None else None,
            "currency": currency,
            "source_type": row.get("quote_source_type"),
            "source_name": row.get("quote_source_name"),
            "source_url": row.get("quote_source_url"),
            "region_code": row.get("quote_region_code"),
            "observed_on": quote_date.isoformat() if quote_date else None,
            "valid_until": valid_until.isoformat() if valid_until else None,
            "tax_treatment": row.get("quote_tax_treatment"),
            "status": status,
        })

    return {
        "status": "PARTIAL_MATERIAL_REFERENCE" if lines else "NO_MATERIAL_LINES",
        "priced_subtotal_by_currency": {
            currency: str(amount) for currency, amount in sorted(subtotals.items())
        },
        "lines": lines,
        "line_count": len(lines),
        "missing_quantity_count": missing_quantity,
        "missing_price_count": missing_price,
        "reference_only_count": reference_only,
        "scope_note": (
            "Metrados automáticos solo para losas BIM Pro con huella convexa y espesor registrados. "
            "Subtotal de cotizaciones vigentes sujeto a revisión; no incluye diseño, refuerzo, "
            "mano de obra, equipos, AIU, impuestos ni aprobación contractual."
        ),
    }


def _build_bim_quantities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    quantities = []
    for entity in entities:
        properties = entity.get("properties") or {}
        system_type = properties.get("Pset_BIMPro_Construction.SystemType")
        if system_type not in {
            "STRUCTURAL_CONCRETE_INTERFLOOR_SLAB",
            "ACCESSIBLE_WATERPROOFED_ROOF_SLAB",
        }:
            continue
        try:
            area = Decimal(str(properties["Pset_BIMPro_Construction.FootprintArea_m2"]))
            thickness = Decimal(str(properties["Pset_BIMPro_Construction.Thickness_m"]))
        except (KeyError, InvalidOperation, TypeError, ValueError):
            continue
        if area <= 0 or thickness <= 0:
            continue
        quantities.append({
            "element_global_id": entity.get("global_id"),
            "element_name": entity.get("name"),
            "system_type": system_type,
            "area_m2": str(area),
            "thickness_m": str(thickness),
            "volume_m3": str(area * thickness),
            "status": "METRADO_PRELIMINAR_IFC",
        })
    return quantities


async def _rows(session: AsyncSession, query: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    result = await session.execute(text(query), params)
    return [_public_value(dict(row)) for row in result.mappings().all()]


async def build_construction_report(
    session: AsyncSession,
    tenant_id: UUID,
    model_version_id: UUID | None = None,
) -> dict[str, Any]:
    params = {"tenant_id": tenant_id, "model_version_id": model_version_id}
    models = await _rows(
        session,
        """
        SELECT mv.id, mv.model_key, mv.version, mv.source_format, mv.lifecycle_status,
               mv.document_ref, mv.metadata, mv.created_at,
               count(*) OVER () AS model_count_total,
               (SELECT count(*) FROM twin_ifc_entities e
                 WHERE e.tenant_id = mv.tenant_id AND e.model_version_id = mv.id) AS entity_count,
               (SELECT count(*) FROM twin_ifc_entities e
                 WHERE e.tenant_id = mv.tenant_id AND e.model_version_id = mv.id
                   AND e.entity_type = 'IFCSPACE') AS space_count,
               (SELECT count(*) FROM twin_bim_material_selections s
                 WHERE s.tenant_id = mv.tenant_id AND s.model_version_id = mv.id
                   AND s.material_id IS NOT NULL) AS assigned_material_count,
               (SELECT count(*) FROM twin_bim_material_selections s
                 WHERE s.tenant_id = mv.tenant_id AND s.model_version_id = mv.id
                   AND s.not_applicable) AS not_applicable_count
          FROM twin_model_versions mv
         WHERE mv.tenant_id = :tenant_id
           AND (CAST(:model_version_id AS uuid) IS NULL
                OR mv.id = CAST(:model_version_id AS uuid))
         ORDER BY mv.created_at DESC
         LIMIT 200
        """,
        params,
    )
    if model_version_id is not None and not models:
        raise ConstructionReportModelNotFound

    bim_quantities = await _rows(
        session,
        """
        SELECT e.global_id, e.name, e.properties
          FROM twin_ifc_entities e
         WHERE e.tenant_id = :tenant_id
           AND (CAST(:model_version_id AS uuid) IS NULL
                OR e.model_version_id = CAST(:model_version_id AS uuid))
           AND e.entity_type = 'IFCSLAB'
         ORDER BY e.name, e.global_id
         LIMIT 5000
        """,
        params,
    )
    entity_types = await _rows(
        session,
        """
        SELECT e.model_version_id, e.entity_type, count(*) AS entity_count
          FROM twin_ifc_entities e
         WHERE e.tenant_id = :tenant_id
           AND (CAST(:model_version_id AS uuid) IS NULL
                OR e.model_version_id = CAST(:model_version_id AS uuid))
         GROUP BY e.model_version_id, e.entity_type
         ORDER BY e.model_version_id, entity_count DESC, e.entity_type
        """,
        params,
    )
    ids_statuses = await _rows(
        session,
        """
        SELECT r.model_version_id, upper(r.status) AS status, count(*) AS result_count
          FROM twin_ids_results r
         WHERE r.tenant_id = :tenant_id
           AND (CAST(:model_version_id AS uuid) IS NULL
                OR r.model_version_id = CAST(:model_version_id AS uuid))
         GROUP BY r.model_version_id, upper(r.status)
         ORDER BY r.model_version_id, upper(r.status)
        """,
        params,
    )
    material_selections = await _rows(
        session,
        """
        SELECT mv.model_key, mv.version, s.element_global_id,
               s.not_applicable, s.selection_note, s.selected_at,
               m.code AS material_code, m.name AS material_name,
               m.brand_reference AS material_brand_reference,
               m.category AS material_category, m.unit AS material_unit, m.country_code,
               e.name AS element_name, e.properties AS ifc_properties,
               quote.currency AS quote_currency, quote.unit_price AS quote_unit_price,
               quote.source_type AS quote_source_type, quote.source_name AS quote_source_name,
               quote.observed_on AS quote_observed_on, quote.valid_until AS quote_valid_until,
               quote.tax_treatment AS quote_tax_treatment, quote.source_url AS quote_source_url,
               quote.region_code AS quote_region_code,
               count(*) OVER () AS total_selection_count
          FROM twin_bim_material_selections s
          JOIN twin_model_versions mv
            ON mv.tenant_id = s.tenant_id AND mv.id = s.model_version_id
          LEFT JOIN construction_materials m
            ON m.tenant_id = s.tenant_id AND m.id = s.material_id
          LEFT JOIN twin_ifc_entities e
            ON e.tenant_id = s.tenant_id AND e.model_version_id = s.model_version_id
           AND e.global_id = s.element_global_id
          LEFT JOIN LATERAL (
              SELECT p.currency, p.unit_price, p.source_type, p.source_name,
                     p.observed_on, p.valid_until, p.tax_treatment, p.source_url,
                     p.region_code
                FROM construction_material_price_observations p
               WHERE p.tenant_id = s.tenant_id AND p.material_id = s.material_id
                 AND p.country_code = m.country_code
               ORDER BY p.observed_on DESC, p.imported_at DESC
               LIMIT 1
          ) quote ON true
         WHERE s.tenant_id = :tenant_id
           AND (CAST(:model_version_id AS uuid) IS NULL
                OR s.model_version_id = CAST(:model_version_id AS uuid))
         ORDER BY mv.model_key, s.element_global_id
         LIMIT 5000
        """,
        params,
    )
    materials = await _rows(
        session,
        """
        SELECT m.code, m.name, m.brand_reference, m.category, m.unit, m.country_code,
               quote.currency, quote.unit_price, quote.source_type, quote.source_name,
               quote.observed_on, quote.valid_until, quote.tax_treatment,
               quote.source_reference, quote.notes,
               count(*) OVER () AS total_material_count
          FROM construction_materials m
          LEFT JOIN LATERAL (
              SELECT p.currency, p.unit_price, p.source_type, p.source_name,
                     p.observed_on, p.valid_until, p.tax_treatment,
                     p.source_reference, p.notes
                FROM construction_material_price_observations p
               WHERE p.tenant_id = m.tenant_id AND p.material_id = m.id
               ORDER BY p.observed_on DESC, p.imported_at DESC
               LIMIT 1
          ) quote ON true
         WHERE m.tenant_id = :tenant_id AND m.active
         ORDER BY m.category, m.name
         LIMIT 2000
        """,
        params,
    )
    inventory = await _rows(
        session,
        """
        SELECT i.sku, i.name, i.unit, i.active,
               coalesce(stock.quantity, 0) AS stock_quantity,
               stock.updated_at AS stock_updated_at,
               count(*) OVER () AS total_inventory_count
          FROM inventory_items i
          LEFT JOIN (
              SELECT tenant_id, item_id, sum(quantity) AS quantity, max(updated_at) AS updated_at
                FROM inventory_stock
               WHERE tenant_id = :tenant_id
               GROUP BY tenant_id, item_id
          ) stock ON stock.tenant_id = i.tenant_id AND stock.item_id = i.id
         WHERE i.tenant_id = :tenant_id
         ORDER BY i.name
         LIMIT 2000
        """,
        params,
    )
    finances = await _rows(
        session,
        """
        SELECT direction, currency, lifecycle_status, count(*) AS document_count,
               sum(subtotal) AS subtotal, sum(tax_amount) AS tax_amount,
               sum(total_amount) AS total_amount, sum(balance_amount) AS balance_amount
          FROM financial_documents
         WHERE tenant_id = :tenant_id
         GROUP BY direction, currency, lifecycle_status
         ORDER BY currency, direction, lifecycle_status
        """,
        params,
    )
    payments = await _rows(
        session,
        """
        SELECT direction, currency, status, count(*) AS payment_count, sum(amount) AS amount
          FROM payments
         WHERE tenant_id = :tenant_id
         GROUP BY direction, currency, status
         ORDER BY currency, direction, status
        """,
        params,
    )
    maintenance = await _rows(
        session,
        """
        SELECT status, count(*) AS order_count, sum(cost_cop) AS reported_cost_cop
          FROM maintenance_orders
         WHERE tenant_id = :tenant_id
         GROUP BY status
         ORDER BY status
        """,
        params,
    )
    model_ids = {model["id"] for model in models}
    filtered_entity_types = [row for row in entity_types if row["model_version_id"] in model_ids]
    filtered_ids_statuses = [row for row in ids_statuses if row["model_version_id"] in model_ids]
    total_model_count = int(models[0].get("model_count_total", len(models))) if models else 0
    total_entities = sum(int(row["entity_count"]) for row in entity_types)
    total_spaces = sum(
        int(row["entity_count"]) for row in entity_types if row["entity_type"] == "IFCSPACE"
    )
    assigned_count = sum(bool(row["material_code"]) for row in material_selections)
    not_applicable_count = sum(bool(row["not_applicable"]) for row in material_selections)
    selected_material_count = sum(bool(row["material_code"]) for row in material_selections)
    not_applicable_rows = sum(bool(row["not_applicable"]) for row in material_selections)
    material_budget = _build_material_budget(material_selections)
    unpriced_selections = sum(
        bool(row["material_code"]) and row["quote_unit_price"] is None
        for row in material_selections
    )
    total_selection_count = (
        int(material_selections[0].get("total_selection_count", len(material_selections)))
        if material_selections
        else 0
    )
    total_material_count = int(materials[0].get("total_material_count", len(materials))) if materials else 0
    total_inventory_count = int(inventory[0].get("total_inventory_count", len(inventory))) if inventory else 0
    data_gaps = [
        {
            "area": "Planificación y avance por etapa",
            "detail": (
                "No existe un plan de etapas ni registros de avance vinculados al modelo BIM; "
                "el informe no inventa fechas, porcentajes ni cumplimiento."
            ),
        },
        {
            "area": "Presupuesto y costo por etapa/proyecto",
            "detail": (
                "Los documentos financieros no tienen vínculo de proyecto/etapa. Sus importes "
                "se muestran solo como totales del tenant y no se atribuyen a este modelo."
            ),
        },
        {
            "area": "Valorización del inventario",
            "detail": (
                "El inventario registra cantidades y unidades, pero no costo unitario ni "
                "asignación a proyecto; no se calcula un valor monetario de existencias."
            ),
        },
        {
            "area": "Costo BIM de materiales",
            "detail": (
                "Se calculan cantidades preliminares para losas con huella y espesor IFC. "
                "El costo solo se subtotaliza cuando hay una cotización de proveedor vigente "
                "y unidad compatible; no equivale a presupuesto aprobado."
            ),
        },
    ]
    if total_model_count > len(models):
        data_gaps.append({
            "area": "Límite de modelos mostrados",
            "detail": f"Se muestran 200 de {total_model_count} modelos; exporta por modelo para obtener su detalle.",
        })
    if total_selection_count > len(material_selections):
        data_gaps.append({
            "area": "Límite de selecciones mostradas",
            "detail": f"Se muestran 5.000 de {total_selection_count} selecciones BIM.",
        })
    if total_material_count > len(materials):
        data_gaps.append({
            "area": "Límite de catálogo",
            "detail": f"Se muestran 2.000 de {total_material_count} materiales activos.",
        })
    if total_inventory_count > len(inventory):
        data_gaps.append({
            "area": "Límite de inventario mostrado",
            "detail": f"Se muestran 2.000 de {total_inventory_count} artículos.",
        })
    return {
        "agent": {
            "name": "Agente de informes de proyecto",
            "mode": "Determinístico; calcula metrados IFC admitidos y costea solo con cotizaciones registradas.",
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "modelo_bim" if model_version_id else "cartera_tenant",
        "selected_model_id": str(model_version_id) if model_version_id else None,
        "models": models,
        "summary": {
            "model_count": total_model_count,
            "ifc_entity_count": total_entities,
            "space_count": total_spaces,
            "material_assignment_count": assigned_count,
            "not_applicable_count": not_applicable_count,
            "material_catalog_count": total_material_count,
            "inventory_item_count": total_inventory_count,
            "financial_document_groups": len(finances),
            "maintenance_order_count": sum(int(row["order_count"]) for row in maintenance),
        },
        "entity_types": filtered_entity_types,
        "ids_statuses": filtered_ids_statuses,
        "material_selections": material_selections,
        "materials": materials,
        "bim_quantities": _build_bim_quantities(bim_quantities),
        "material_budget": material_budget,
        "inventory": inventory,
        "financials": finances,
        "payments": payments,
        "maintenance": maintenance,
        "data_quality": {
            "material_selection_rows": len(material_selections),
            "total_material_selection_rows": total_selection_count,
            "selected_material_rows": selected_material_count,
            "not_applicable_rows": not_applicable_rows,
            "selected_materials_without_quote": unpriced_selections,
            "financials_are_project_attributed": False,
            "stages_are_configured": False,
            "data_gaps": data_gaps,
        },
    }


def _safe(value: Any) -> str:
    return escape("" if value is None else str(value), quote=True)


def _count(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _svg_bars(rows: list[dict[str, Any]], label_key: str, value_key: str, title: str) -> str:
    visible = rows[:8]
    max_value = max((_count(row.get(value_key)) for row in visible), default=0) or 1
    bars = []
    for index, row in enumerate(visible):
        y = 28 + index * 36
        label = _safe(row.get(label_key, "Sin nombre"))
        value = _count(row.get(value_key))
        width = round(360 * value / max_value)
        bars.append(
            f'<text x="0" y="{y + 13}" class="chart-label">{label[:34]}</text>'
            f'<rect x="200" y="{y}" width="{width}" height="20" rx="5" class="chart-bar"/>'
            f'<text x="{210 + width}" y="{y + 14}" class="chart-value">{value}</text>'
        )
    if not bars:
        bars.append('<text x="0" y="34" class="chart-label">Sin datos registrados</text>')
    height = max(74, 20 + len(visible) * 36)
    return (
        f'<figure class="chart"><figcaption>{_safe(title)}</figcaption>'
        f'<svg role="img" aria-label="{_safe(title)}" viewBox="0 0 620 {height}" '
        f'xmlns="http://www.w3.org/2000/svg">{"".join(bars)}</svg></figure>'
    )


def render_construction_report_html(report: dict[str, Any]) -> str:
    summary = report["summary"]
    models = report["models"]
    gaps = report["data_quality"]["data_gaps"]

    def table(headers: list[str], rows: list[list[Any]]) -> str:
        head = "".join(f"<th>{_safe(label)}</th>" for label in headers)
        body = "".join(
            "<tr>" + "".join(f"<td>{_safe(value)}</td>" for value in row) + "</tr>"
            for row in rows
        )
        if not body:
            body = f'<tr><td colspan="{len(headers)}">Sin registros disponibles</td></tr>'
        return f"<div class=\"table-wrap\"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    model_rows = [
        [
            row["model_key"],
            row["version"],
            row["source_format"],
            row["lifecycle_status"],
            row["entity_count"],
            row["space_count"],
            row["assigned_material_count"],
            row["not_applicable_count"],
        ]
        for row in models
    ]
    material_categories = Counter(
        row["category"] for row in report["materials"] if row.get("category")
    )
    catalog_rows = []
    for row in report["materials"]:
        minimum, average, maximum = _catalog_range(row.get("notes"))
        catalog_rows.append([
            row["code"],
            row["name"],
            row.get("brand_reference") or "No especificada",
            row["category"],
            row["country_code"],
            row["unit"],
            minimum or "—",
            average or row.get("unit_price") or "—",
            maximum or "—",
            row.get("currency") or "—",
            row.get("source_type") or "—",
            row.get("source_name") or "—",
            row.get("observed_on") or "—",
            row.get("valid_until") or "—",
            row.get("tax_treatment") or "—",
            row.get("source_reference") or "—",
            "No observado en 2027",
        ])
    entity_rows = [
        [row["entity_type"], row["entity_count"]]
        for row in report["entity_types"][:100]
    ]
    selection_rows = [
        [
            row["model_key"],
            row["element_global_id"],
            "No aplica" if row["not_applicable"] else row["material_name"] or "Sin material",
            row["material_code"] or "—",
            row.get("material_brand_reference") or "—",
            row["material_unit"] or "—",
            row["quote_unit_price"] or "Sin cotización",
            row["quote_currency"] or "—",
            row["quote_source_name"] or "—",
            row["quote_observed_on"] or "—",
        ]
        for row in report["material_selections"][:300]
    ]
    quantity_rows = [
        [
            row["element_global_id"] or "—",
            row["element_name"] or "—",
            row["system_type"],
            row["area_m2"],
            row["thickness_m"],
            row["volume_m3"],
            row["status"],
        ]
        for row in report.get("bim_quantities", [])
    ]
    budget_rows = [
        [
            row["element_global_id"] or "—",
            row["material_code"] or "—",
            row["material_name"] or "Sin material",
            row.get("material_brand_reference") or "—",
            row["quantity"] or "—",
            row["unit"] or "—",
            row["unit_price"] or "—",
            row["line_total"] or "—",
            row["currency"] or "—",
            row["source_name"] or "—",
            row["region_code"] or "—",
            row["observed_on"] or "—",
            row["valid_until"] or "—",
            row["status"],
        ]
        for row in report.get("material_budget", {}).get("lines", [])
    ]
    inventory_rows = [
        [row["sku"], row["name"], row["stock_quantity"], row["unit"], row["stock_updated_at"] or "—"]
        for row in report["inventory"][:300]
    ]
    finance_rows = [
        [
            row["direction"],
            row["currency"],
            row["lifecycle_status"],
            row["document_count"],
            row["total_amount"] or "0",
            row["balance_amount"] or "0",
        ]
        for row in report["financials"]
    ]
    maintenance_rows = [
        [row["status"], row["order_count"], row["reported_cost_cop"] or "0"]
        for row in report["maintenance"]
    ]
    gap_list = "".join(
        f'<article class="gap"><strong>{_safe(row["area"])}</strong><p>{_safe(row["detail"])}</p></article>'
        for row in gaps
    )
    charts = _svg_bars(report["entity_types"], "entity_type", "entity_count", "Registros IFC por tipo")
    material_chart = _svg_bars(
        [
            {"category": category, "material_count": count}
            for category, count in material_categories.most_common()
        ],
        "category",
        "material_count",
        "Referencias de materiales por categoría",
    )
    estimate_totals = report.get("material_budget", {}).get("priced_subtotal_by_currency", {})
    estimate_summary = " · ".join(
        f"{currency} {amount}" for currency, amount in estimate_totals.items()
    ) or "Sin cotizaciones vigentes compatibles"
    insight = (
        f"El corte contiene {summary['model_count']} modelos, {summary['ifc_entity_count']} registros IFC y "
        f"{summary['material_assignment_count']} selecciones de material registradas en la plataforma. "
        f"El subtotal BIM de materiales calculado es {estimate_summary}; no incluye partidas sin "
        "precio compatible ni se presenta como presupuesto aprobado."
    )
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de proyecto y avance</title><style>
:root{{--ink:#14231e;--muted:#60716b;--green:#167653;--line:#dce7e1;--paper:#f4f7f5;--amber:#9a6510}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:14px/1.55 Inter,Segoe UI,Arial,sans-serif}}
main{{max-width:1180px;margin:auto;padding:36px 22px 60px}}header{{padding:30px;border-radius:20px;color:white;background:linear-gradient(125deg,#102b23,#176947 68%,#73a984)}}
.eyebrow{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;opacity:.78}}h1{{margin:8px 0;font-size:clamp(28px,5vw,46px);line-height:1.08}}header p{{max-width:780px;margin:12px 0 0;color:#e3f2e9}}
.meta,.cards,.charts,.gap-grid{{display:grid;gap:14px}}.meta{{grid-template-columns:repeat(2,minmax(0,1fr));margin-top:22px;font-size:12px}}
.cards{{grid-template-columns:repeat(4,minmax(0,1fr));margin:20px 0}}.card,section{{border:1px solid var(--line);border-radius:14px;background:white}}
.card{{padding:18px}}.card span{{display:block;color:var(--muted);font-size:11px}}.card strong{{display:block;margin-top:8px;font-size:25px}}
section{{margin-top:18px;padding:22px}}h2{{margin:0 0 14px;font-size:20px}}h3{{margin:0}}.charts{{grid-template-columns:1fr}}.chart{{margin:0;padding:16px;border:1px solid var(--line);border-radius:12px}}
.chart figcaption{{margin-bottom:12px;font-weight:700}}.chart svg{{width:100%;height:auto;overflow:visible}}.chart-label{{fill:#42564d;font-size:11px}}.chart-value{{fill:#1b3329;font-size:11px;font-weight:700}}.chart-bar{{fill:#3a9a70}}
.table-wrap{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-size:12px}}th,td{{padding:10px 12px;border-bottom:1px solid #e8eeea;text-align:left;white-space:nowrap}}th{{color:#53655e;background:#f3f7f4;font-size:10px;text-transform:uppercase;letter-spacing:.05em}}td{{max-width:380px;overflow:hidden;text-overflow:ellipsis}}
.gap-grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}.gap{{padding:15px;border-left:3px solid #d59a33;border-radius:8px;background:#fff9ed}}.gap p{{margin:6px 0 0;color:#5f625e;font-size:12px}}
.notice{{padding:14px;border:1px solid #ead4a6;border-radius:10px;color:#614615;background:#fff8e9;font-size:12px}}footer{{margin-top:25px;color:var(--muted);font-size:11px}}
@media(max-width:720px){{main{{padding:18px 12px}}.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.meta,.gap-grid{{grid-template-columns:1fr}}section{{padding:15px}}}}
@media print{{body{{background:white}}main{{max-width:none;padding:0}}header{{print-color-adjust:exact;-webkit-print-color-adjust:exact}}}}
</style></head><body><main>
<header><div class="eyebrow">Conjunto Inteligente · Agente de informes</div><h1>Informe de proyecto y avance</h1>
<p>Instantánea generada con información registrada en la plataforma. Los datos no disponibles se identifican y no se reemplazan por estimaciones.</p>
<div class="meta"><span>Generado: {_safe(report['generated_at'])}</span><span>Alcance: {_safe(report['scope'])}</span></div></header>
<div class="cards">
<article class="card"><span>Modelos BIM</span><strong>{_safe(summary['model_count'])}</strong></article>
<article class="card"><span>Registros IFC totales</span><strong>{_safe(summary['ifc_entity_count'])}</strong><small>Incluyen elementos, geometría, relaciones y propiedades</small></article>
<article class="card"><span>Selecciones de material en plataforma</span><strong>{_safe(summary['material_assignment_count'])}</strong></article>
<article class="card"><span>Artículos en inventario</span><strong>{_safe(summary['inventory_item_count'])}</strong></article></div>
<section><h2>Lectura ejecutiva</h2><p>{_safe(insight)}</p></section>
<section><h2>Modelos y espacios</h2>{table(['Modelo','Versión','Formato','Estado','Registros IFC','Espacios IFC','Selecciones de material','No aplica'],model_rows)}</section>
<section><h2>Estadísticas del modelo y catálogo</h2><div class="charts">{charts}{material_chart}</div>
<h3>Registros por tipo IFC</h3>{table(['Tipo IFC','Cantidad'],entity_rows)}</section>
<section><h2>Catálogo de precios de referencia</h2>
<p class="notice">Se muestran las referencias y rangos proporcionados para el periodo reportado, con su marca, fuente y tratamiento fiscal. El archivo no incluye URL, día exacto ni vigencia; no contiene precios observados de 2027. La columna 2027 queda explícitamente como no observada.</p>
{table(['Código','Material','Marca / referencia','Categoría','País','Unidad','Mínimo 2026','Promedio 2026','Máximo 2026','Moneda','Tipo','Fuente','Periodo','Vigente hasta','Tratamiento fiscal','Archivo referencia','Estado 2027'],catalog_rows)}</section>
<section><h2>Metrados BIM de losas</h2><p class="notice">El volumen es huella convexa IFC × espesor configurado; es un metrado preliminar, no un cálculo estructural ni una cantidad de compra.</p>
{table(['GlobalId','Elemento','Sistema','Área (m²)','Espesor (m)','Volumen (m³)','Estado'],quantity_rows)}</section>
<section><h2>Materiales, selecciones y cotizaciones</h2><p class="notice">Las cotizaciones son referencias con fecha y fuente; los subtotales solo se calculan cuando coinciden con un metrado IFC y una cotización vigente de proveedor.</p>
{table(['Modelo','GlobalId','Selección','Código','Marca / referencia','Unidad','Precio de referencia','Moneda','Fuente','Fecha observada'],selection_rows)}</section>
<section><h2>Presupuesto preliminar de materiales BIM</h2><p class="notice">{_safe(report.get('material_budget', {}).get('scope_note', ''))} Subtotales vigentes: {_safe(estimate_summary)}.</p>
{table(['GlobalId','Código','Material','Marca / referencia','Cantidad','Unidad','Precio unitario','Subtotal','Moneda','Fuente','Región','Fecha','Vigente hasta','Estado'],budget_rows)}</section>
<section><h2>Inventario disponible</h2><p>Las cantidades se muestran por unidad; no se suman unidades distintas ni se calcula un valor monetario sin costo unitario registrado.</p>
{table(['SKU','Artículo','Existencia','Unidad','Actualizado'],inventory_rows)}</section>
<section><h2>Finanzas del tenant</h2><p class="notice">No atribuibles a un proyecto o etapa con los datos actuales.</p>
{table(['Dirección','Moneda','Estado','Documentos','Total registrado','Saldo registrado'],finance_rows)}
<h3>Pagos contabilizados y en trámite</h3>{table(['Dirección','Moneda','Estado','Pagos','Importe'],report['payments'] and [[r['direction'],r['currency'],r['status'],r['payment_count'],r['amount'] or '0'] for r in report['payments']] or [])}</section>
<section><h2>Órdenes operativas</h2>{table(['Estado','Órdenes','Costo reportado (COP)'],maintenance_rows)}</section>
<section><h2>Etapas, presupuesto y cumplimiento</h2><p class="notice">El costo de materiales BIM se muestra por separado. No se informa un total de obra, AIU, impuestos, costo real ni porcentaje de avance mientras no haya APU completo y programación vinculada al modelo.</p></section>
<section><h2>Cobertura y datos pendientes</h2><div class="gap-grid">{gap_list}</div></section>
<footer>Agente: {_safe(report['agent']['name'])} · {_safe(report['agent']['mode'])}<br>Este informe es una instantánea al momento de generación; vuelva a generarlo para consultar cambios recientes.</footer>
</main></body></html>"""


def _excel_cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(Decimal(value))
        except InvalidOperation:
            return value
    return str(value)


def _excel_safe_text(value: Any) -> str:
    text_value = "" if value is None else str(value)
    if text_value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + text_value
    return text_value


def _sanitize_excel_formulas(workbook: Workbook) -> None:
    dangerous_prefixes = ("=", "+", "-", "@")
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.lstrip(" \t\r\n").startswith(dangerous_prefixes):
                    cell.value = "'" + cell.value


def render_construction_report_xlsx(report: dict[str, Any]) -> bytes:
    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "Resumen"
    summary_sheet.append(["Informe de proyecto y avance"])
    summary_sheet.append(["Generado", report["generated_at"]])
    summary_sheet.append(["Alcance", report["scope"]])
    summary_sheet.append(["Agente", report["agent"]["name"]])
    summary_sheet.append([])
    summary_sheet.append(["Indicador", "Valor"])
    for label, key in (
        ("Modelos BIM", "model_count"),
        ("Registros IFC totales", "ifc_entity_count"),
        ("Espacios IFC", "space_count"),
        ("Selecciones de material en plataforma", "material_assignment_count"),
        ("Selecciones No aplica", "not_applicable_count"),
        ("Materiales en catálogo", "material_catalog_count"),
        ("Artículos de inventario", "inventory_item_count"),
        ("Grupos de documentos financieros", "financial_document_groups"),
        ("Órdenes operativas", "maintenance_order_count"),
    ):
        summary_sheet.append([label, report["summary"][key]])
    summary_sheet.append([])
    summary_sheet.append(["Nota", "Importes financieros sin vínculo verificable a proyecto/etapa."])
    summary_sheet.append(["Nota", "No se calculan costos de inventario ni avances por etapa si faltan datos fuente."])

    stages = workbook.create_sheet("Etapas y costos")
    stages.append(["Etapa", "Inicio planificado", "Fin planificado", "Avance %", "Presupuesto", "Costo real", "Moneda", "Estado", "Variación"])
    for phase in (
        "Preliminares y replanteo", "Cimentación", "Estructura",
        "Mampostería y cubierta", "Instalaciones MEP",
        "Acabados y carpintería", "Pruebas y entrega",
    ):
        stages.append([phase, None, None, None, None, None, None, "No programada", None])

    models = workbook.create_sheet("Modelos BIM")
    models.append(["ID modelo", "Clave", "Versión", "Formato", "Estado", "Creado", "Registros IFC", "Espacios", "Selecciones de material", "No aplica"])
    for row in report["models"]:
        models.append([
            row["id"], row["model_key"], row["version"], row["source_format"],
            row["lifecycle_status"], row["created_at"], row["entity_count"],
            row["space_count"], row["assigned_material_count"], row["not_applicable_count"],
        ])

    entity_sheet = workbook.create_sheet("IFC por tipo")
    entity_sheet.append(["ID modelo", "Tipo IFC", "Cantidad"])
    for row in report["entity_types"]:
        entity_sheet.append([row["model_version_id"], row["entity_type"], row["entity_count"]])
    if len(report["entity_types"]) > 0:
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = "Registros IFC por tipo"
        chart.y_axis.title = "Tipo IFC"
        chart.x_axis.title = "Cantidad"
        data_ref = Reference(entity_sheet, min_col=3, min_row=1, max_row=min(entity_sheet.max_row, 11))
        labels_ref = Reference(entity_sheet, min_col=2, min_row=2, max_row=min(entity_sheet.max_row, 11))
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(labels_ref)
        summary_sheet.add_chart(chart, "D2")

    selections = workbook.create_sheet("Materiales y precios")
    selections.append([
        "Modelo", "Versión", "GlobalId", "Estado", "Código", "Material",
        "Marca / referencia", "Categoría", "Unidad", "Precio referencia", "Moneda", "Tipo fuente",
        "Fuente", "Observado", "Vigente hasta", "Impuesto", "Nota",
    ])
    for row in report["material_selections"]:
        selections.append([
            row["model_key"], row["version"], row["element_global_id"],
            "No aplica" if row["not_applicable"] else "Asignado" if row["material_code"] else "Sin asignar",
            row["material_code"], row["material_name"], row.get("material_brand_reference"),
            row["material_category"], row["material_unit"],
            _excel_cell(row["quote_unit_price"]), row["quote_currency"], row["quote_source_type"],
            row["quote_source_name"], row["quote_observed_on"], row["quote_valid_until"],
            row["quote_tax_treatment"], row["selection_note"],
        ])
    _sanitize_excel_formulas(workbook)
    catalog = workbook.create_sheet("Catálogo de precios")
    catalog.append([
        "Código", "Material", "Marca / referencia", "Categoría", "País", "Unidad",
        "Mínimo 2026", "Promedio 2026", "Máximo 2026", "Moneda",
        "Tipo", "Fuente", "Fecha", "Vigente hasta", "Tratamiento fiscal",
        "Archivo referencia", "Nota de procedencia",
    ])
    for row in report["materials"]:
        minimum, average, maximum = _catalog_range(row.get("notes"))
        catalog.append([
            row["code"], row["name"], row.get("brand_reference"), row["category"],
            row["country_code"], row["unit"],
            _excel_cell(minimum), _excel_cell(average or row["unit_price"]), _excel_cell(maximum),
            row["currency"], row["source_type"], row["source_name"], row["observed_on"],
            row["valid_until"], row["tax_treatment"], row["source_reference"], row["notes"],
        ])

    scenarios = workbook.create_sheet("Escenarios 2026-2027")
    scenarios.append([
        "Código", "Material", "Categoría", "País", "Unidad", "Moneda",
        "Promedio 2026", "Inflación 2027",
        "Promedio 2027 proyectado", "Min 2026", "Max 2026",
        "Estado 2027", "Fuente 2026",
    ])
    for row_number, row in enumerate(report["materials"], start=2):
        minimum, average, maximum = _catalog_range(row.get("notes"))
        scenarios.append([
            row["code"], row["name"], row["category"], row["country_code"], row["unit"],
            row["currency"], _excel_cell(average or row["unit_price"]), None, None,
            _excel_cell(minimum), _excel_cell(maximum),
            "PROYECCIÓN - ajustar inflación; no es mercado observado",
            row["source_name"],
        ])
        scenarios.cell(
            row_number,
            8,
            '=IF(D%d="CO",Supuestos!$B$8,IF(D%d="PE",Supuestos!$B$9,""))' % (row_number, row_number),
        )
        scenarios.cell(
            row_number,
            9,
            '=IF(OR(G%d="",H%d=""),"",G%d*(1+H%d))' % (row_number, row_number, row_number, row_number),
        )
    scenario_chart = LineChart()
    scenario_chart.title = "Referencia 2026 y proyección 2027 · primer bloque del catálogo"
    scenario_chart.y_axis.title = "Precio"
    scenario_chart.x_axis.title = "Artículo"
    if len(report["materials"]) > 0:
        max_scenario_row = min(scenarios.max_row, 31)
        scenario_chart.add_data(
            Reference(scenarios, min_col=7, max_col=9, min_row=1, max_row=max_scenario_row),
            titles_from_data=True,
        )
        scenario_chart.set_categories(
            Reference(scenarios, min_col=1, min_row=2, max_row=max_scenario_row)
        )
        scenarios.add_chart(scenario_chart, "O2")
    inventory = workbook.create_sheet("Inventario")
    inventory.append(["SKU", "Artículo", "Unidad", "Existencia", "Activo", "Actualizado"])
    for row in report["inventory"]:
        inventory.append([
            row["sku"], row["name"], row["unit"], _excel_cell(row["stock_quantity"]),
            row["active"], row["stock_updated_at"],
        ])
    finances = workbook.create_sheet("Finanzas tenant")
    finances.append(["Dirección", "Moneda", "Estado", "Documentos", "Subtotal", "Impuestos", "Total", "Saldo"])
    for row in report["financials"]:
        finances.append([
            row["direction"], row["currency"], row["lifecycle_status"], row["document_count"],
            _excel_cell(row["subtotal"]), _excel_cell(row["tax_amount"]),
            _excel_cell(row["total_amount"]), _excel_cell(row["balance_amount"]),
        ])
    payments = workbook.create_sheet("Pagos tenant")
    payments.append(["Dirección", "Moneda", "Estado", "Cantidad", "Importe"])
    for row in report["payments"]:
        payments.append([row["direction"], row["currency"], row["status"], row["payment_count"], _excel_cell(row["amount"])])
    operations = workbook.create_sheet("Operación")
    operations.append(["Estado orden", "Cantidad", "Costo reportado COP"])
    for row in report["maintenance"]:
        operations.append([row["status"], row["order_count"], _excel_cell(row["reported_cost_cop"])])
    coverage = workbook.create_sheet("Cobertura y brechas")
    coverage.append(["Área", "Limitación / requisito de datos"])
    for row in report["data_quality"]["data_gaps"]:
        coverage.append([row["area"], row["detail"]])
    bim_budget = workbook.create_sheet("Metrados y costo BIM")
    bim_budget.append(["METRADOS IFC PRELIMINARES"])
    bim_budget.append(["GlobalId", "Elemento", "Sistema", "Área (m²)", "Espesor (m)", "Volumen (m³)", "Estado"])
    for row in report.get("bim_quantities", []):
        bim_budget.append([
            _excel_safe_text(row["element_global_id"]),
            _excel_safe_text(row["element_name"]),
            _excel_safe_text(row["system_type"]),
            _excel_cell(row["area_m2"]),
            _excel_cell(row["thickness_m"]),
            _excel_cell(row["volume_m3"]),
            row["status"],
        ])
    bim_budget.append([])
    bim_budget.append(["COSTEO PRELIMINAR DE MATERIALES"])
    bim_budget.append([
        "GlobalId", "Código", "Material", "Cantidad", "Unidad", "Precio unitario",
        "Subtotal", "Moneda", "Fuente", "Región", "Fecha", "Vigente hasta", "Estado",
    ])
    for row in report.get("material_budget", {}).get("lines", []):
        bim_budget.append([
            _excel_safe_text(row["element_global_id"]),
            _excel_safe_text(row["material_code"]),
            _excel_safe_text(row["material_name"]),
            _excel_cell(row["quantity"]),
            _excel_safe_text(row["unit"]),
            _excel_cell(row["unit_price"]),
            _excel_cell(row["line_total"]),
            _excel_safe_text(row["currency"]),
            _excel_safe_text(row["source_name"]),
            _excel_safe_text(row["region_code"]),
            row["observed_on"],
            row["valid_until"],
            row["status"],
        ])
    bim_budget.append([])
    bim_budget.append(["Subtotal de cotizaciones vigentes sujeto a revisión"])
    for currency, amount in report.get("material_budget", {}).get("priced_subtotal_by_currency", {}).items():
        bim_budget.append([currency, _excel_cell(amount)])
    bim_budget.append([report.get("material_budget", {}).get("scope_note", "")])

    budget = workbook.create_sheet("Presupuesto")
    budget.append([
        "Capítulo", "Partida", "Unidad", "Cantidad", "Costo unitario",
        "Costo directo", "AIU %", "AIU", "Base impuestos", "Impuesto %",
        "Impuestos", "Presupuesto total", "Costo real", "Variación", "Moneda",
    ])
    phase_names = [
        "Preliminares y replanteo", "Cimentación", "Estructura",
        "Mampostería y cubierta", "Instalaciones MEP",
        "Acabados y carpintería", "Pruebas y entrega",
    ]
    for row_number, phase in enumerate(phase_names, start=2):
        budget.append([phase, None, None, None, None, None, None, None, None, None, None, None, None, None, None])
        budget.cell(row_number, 7, '=IF(Supuestos!$B$2="","",Supuestos!$B$2)')
        budget.cell(row_number, 5, f'=IF(COUNTIF(APU!$A:$A,A{row_number})=0,"",SUMIF(APU!$A:$A,A{row_number},APU!$I:$I))')
        budget.cell(row_number, 6, f'=IF(OR(D{row_number}="",E{row_number}=""),"",D{row_number}*E{row_number})')
        budget.cell(row_number, 8, f'=IF(OR(F{row_number}="",G{row_number}=""),"",F{row_number}*G{row_number})')
        budget.cell(row_number, 10, '=IF(Supuestos!$B$3="","",Supuestos!$B$3)')
        budget.cell(row_number, 11, f'=IF(OR(I{row_number}="",J{row_number}=""),"",I{row_number}*J{row_number})')
        budget.cell(row_number, 12, f'=IF(F{row_number}="","",F{row_number}+H{row_number}+K{row_number})')
        budget.cell(row_number, 14, f'=IF(OR(L{row_number}="",M{row_number}=""),"",M{row_number}-L{row_number})')

    apu = workbook.create_sheet("APU")
    apu.append([
        "Capítulo", "Código recurso", "Recurso", "País", "Unidad",
        "Moneda", "Cantidad por unidad", "Precio unitario",
        "Costo por unidad", "Fecha precio",
    ])
    apu.append([None, None, None, None, None, None, None, None, None, None])
    apu["H2"] = '=IFERROR(INDEX(\'Fuentes de precios\'!$H:$H,MATCH(B2&"|"&D2&"|"&E2&"|"&F2,\'Fuentes de precios\'!$A:$A,0))*(1+IF(Supuestos!$B$5="",0,Supuestos!$B$5)),"")'
    apu["I2"] = '=IF(OR(G2="",H2=""),"",G2*(1+IF(Supuestos!$B$4="",0,Supuestos!$B$4))*H2)'
    apu["J2"] = '=IFERROR(INDEX(\'Fuentes de precios\'!$J:$J,MATCH(B2&"|"&D2&"|"&E2&"|"&F2,\'Fuentes de precios\'!$A:$A,0)),"")'

    for sheet_name in ("Mano de obra", "Maquinaria", "Suministros"):
        resource_sheet = workbook.create_sheet(sheet_name)
        resource_sheet.append(["Código", "Recurso", "Unidad", "Moneda", "Cantidad", "Precio unitario", "Subtotal"])
        resource_sheet.append([None, None, None, None, None, None, None])
        resource_sheet["G2"] = '=IF(OR(E2="",F2=""),"",E2*F2)'

    schedule = workbook.create_sheet("Cronograma")
    schedule.append(["Etapa", "Inicio planificado", "Duración (días)", "Fin planificado", "Avance %", "Responsable", "Estado"])
    for row_number, phase in enumerate(phase_names, start=2):
        schedule.append([phase, None, None, None, None, None, "No programada"])
        schedule.cell(row_number, 4, f'=IF(OR(B{row_number}="",C{row_number}=""),"",B{row_number}+C{row_number})')
        stage_row = row_number
        stages.cell(stage_row, 2, f'=IF(Cronograma!B{row_number}="","",Cronograma!B{row_number})')
        stages.cell(stage_row, 3, f'=IF(Cronograma!D{row_number}="","",Cronograma!D{row_number})')
        stages.cell(stage_row, 4, f'=IF(Cronograma!E{row_number}="","",Cronograma!E{row_number})')
        stages.cell(stage_row, 5, f'=IF(Presupuesto!L{row_number}="","",Presupuesto!L{row_number})')
        stages.cell(stage_row, 6, f'=IF(Presupuesto!M{row_number}="","",Presupuesto!M{row_number})')
        stages.cell(stage_row, 7, f'=IF(Presupuesto!O{row_number}="","",Presupuesto!O{row_number})')
        stages.cell(stage_row, 8, f'=Cronograma!G{row_number}')
        stages.cell(stage_row, 9, f'=IF(OR(E{stage_row}="",F{stage_row}=""),"",F{stage_row}-E{stage_row})')

    progress_validation = DataValidation(type="decimal", operator="between", formula1="0", formula2="100", allow_blank=True)
    progress_validation.error = "El avance debe estar entre 0 y 100."
    progress_validation.errorTitle = "Avance no válido"
    schedule.add_data_validation(progress_validation)
    progress_validation.add("E2:E8")
    schedule.conditional_formatting.add("E2:E8", DataBarRule(start_type="num", start_value=0, end_type="num", end_value=100, color="63C384", showValue=True))
    status_validation = DataValidation(type="list", formula1='"No programada,Planificada,En curso,Completada,Atrasada"', allow_blank=False)
    schedule.add_data_validation(status_validation)
    status_validation.add("G2:G8")
    amount_validation = DataValidation(
        type="decimal",
        operator="greaterThanOrEqual",
        formula1="0",
        allow_blank=True,
    )
    budget.add_data_validation(amount_validation)
    for cell_range in ("D2:D8", "I2:I8", "M2:M8"):
        amount_validation.add(cell_range)

    cashflow = workbook.create_sheet("Flujo de caja")
    cashflow.append(["Periodo", "Desembolso planificado", "Desembolso real", "Variación", "Hito / fuente"])
    for row_number in range(2, 14):
        cashflow.append([None, None, None, f'=IF(OR(B{row_number}="",C{row_number}=""),"",C{row_number}-B{row_number})', None])
    curve = workbook.create_sheet("Curva S")
    curve.append(["Periodo", "Plan acumulado", "Real acumulado"])
    for row_number in range(2, 14):
        source_row = row_number
        curve.append([
            f'=IF(\'Flujo de caja\'!A{source_row}="","",\'Flujo de caja\'!A{source_row})',
            f'=IF(A{row_number}="","",SUM(\'Flujo de caja\'!B$2:B{source_row}))',
            f'=IF(A{row_number}="","",SUM(\'Flujo de caja\'!C$2:C{source_row}))',
        ])
    cash_chart = LineChart()
    cash_chart.title = "Curva S · valores registrados"
    cash_chart.y_axis.title = "Importe (moneda por periodo)"
    cash_chart.x_axis.title = "Periodo"
    cash_chart.add_data(Reference(curve, min_col=2, max_col=3, min_row=1, max_row=13), titles_from_data=True)
    cash_chart.set_categories(Reference(curve, min_col=1, min_row=2, max_row=13))
    curve.add_chart(cash_chart, "E2")

    assumptions = workbook.create_sheet("Supuestos")
    assumptions.append(["Parámetro", "Valor", "Unidad", "Estado / fuente"])
    assumptions.append(["AIU general", None, "%", "Por confirmar; no usar sin aprobación"])
    assumptions.append(["IVA / impuesto aplicable", None, "%", "Verificar según jurisdicción y tratamiento fiscal"])
    assumptions.append(["Desperdicio", None, "%", "Por confirmar por partida"])
    assumptions.append(["Ajuste de precios", None, "%", "Por confirmar; validar índice y vigencia"])
    quote_dates = [row["observed_on"] for row in report["materials"] if row.get("observed_on")]
    assumptions.append([
        "Fecha más reciente de precios",
        max(quote_dates) if quote_dates else "[POR CONFIRMAR]",
        "",
        "Observación de precio, no feed en tiempo real",
    ])
    assumptions.append(["Vigencia de la propuesta", None, "días", "Por confirmar"])
    assumptions.append(["Inflación proyectada Colombia 2027", None, "%", "No observada: ingresar índice aprobado"])
    assumptions.append(["Inflación proyectada Perú 2027", None, "%", "No observada: ingresar índice aprobado"])
    for defined_name, cell in (
        ("AIU_General", "$B$2"),
        ("IVA_Aplicable", "$B$3"),
        ("Desperdicio", "$B$4"),
        ("Ajuste_Precios", "$B$5"),
        ("Inflacion_CO_2027", "$B$8"),
        ("Inflacion_PE_2027", "$B$9"),
    ):
        workbook.defined_names.add(DefinedName(defined_name, attr_text=f"'Supuestos'!{cell}"))
    percentage_validation = DataValidation(type="decimal", operator="between", formula1="0", formula2="1", allow_blank=True)
    percentage_validation.error = "Ingresa una tasa decimal entre 0 y 1 (por ejemplo, 0,19 para 19%)."
    assumptions.add_data_validation(percentage_validation)
    percentage_validation.add("B2:B7")

    price_sources = workbook.create_sheet("Fuentes de precios")
    price_sources.append(["Clave búsqueda", "Código", "Material", "Marca / referencia", "Categoría", "País", "Unidad", "Moneda", "Precio unitario", "Fuente", "Observado", "Vigente hasta", "Tipo", "Impuesto"])
    for row in report["materials"]:
        search_key = _excel_safe_text("|".join(
            str(row.get(key) or "") for key in ("code", "country_code", "unit", "currency")
        ))
        price_sources.append([
            search_key, _excel_safe_text(row["code"]), _excel_safe_text(row["name"]),
            _excel_safe_text(row.get("brand_reference")), _excel_safe_text(row["category"]),
            _excel_safe_text(row["country_code"]),
            _excel_safe_text(row["unit"]), _excel_safe_text(row["currency"]),
            _excel_cell(row["unit_price"]), _excel_safe_text(row["source_name"]),
            _excel_safe_text(row["observed_on"]), _excel_safe_text(row["valid_until"]),
            _excel_safe_text(row["source_type"]), _excel_safe_text(row["tax_treatment"]),
        ])

    summary_sheet.append(["Presupuesto total (formula)", '=IF(COUNT(Presupuesto!L2:L8)=0,"",SUM(Presupuesto!L2:L8))'])
    budget_total_row = summary_sheet.max_row
    summary_sheet.append(["Costo real registrado (formula)", '=IF(COUNT(Presupuesto!M2:M8)=0,"",SUM(Presupuesto!M2:M8))'])
    actual_total_row = summary_sheet.max_row
    summary_sheet.append([
        "Variación presupuestal (formula)",
        f'=IF(OR(B{budget_total_row}="",B{actual_total_row}=""),"",B{actual_total_row}-B{budget_total_row})',
    ])
    summary_sheet.append([])
    material_category_counts = Counter(
        row["category"] for row in report["materials"] if row.get("category")
    )
    category_header_row = summary_sheet.max_row + 1
    summary_sheet.append(["Categoría de material", "Registros en catálogo"])
    for category, count in material_category_counts.most_common():
        summary_sheet.append([_excel_safe_text(category), count])
    if material_category_counts:
        category_chart = DoughnutChart()
        category_chart.title = "Materiales por categoría"
        category_chart.holeSize = 58
        category_chart.add_data(Reference(
            summary_sheet,
            min_col=2,
            min_row=category_header_row,
            max_row=category_header_row + len(material_category_counts),
        ), titles_from_data=True)
        category_chart.set_categories(Reference(
            summary_sheet,
            min_col=1,
            min_row=category_header_row + 1,
            max_row=category_header_row + len(material_category_counts),
        ))
        summary_sheet.add_chart(category_chart, "D18")
    budget_chart = BarChart()
    budget_chart.type = "bar"
    budget_chart.title = "Presupuesto por etapa · editable"
    budget_chart.y_axis.title = "Etapa"
    budget_chart.x_axis.title = "Importe"
    budget_chart.add_data(Reference(budget, min_col=12, min_row=1, max_row=8), titles_from_data=True)
    budget_chart.set_categories(Reference(budget, min_col=1, min_row=2, max_row=8))
    budget.add_chart(budget_chart, "Q2")

    def add_table(sheet, name: str) -> None:
        if sheet.max_row < 2:
            sheet.append([None] * sheet.max_column)
        table = Table(displayName=name, ref=sheet.dimensions)
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        sheet.add_table(table)

    for sheet, table_name in (
        (stages, "StageCostTable"),
        (models, "BimModelsTable"),
        (entity_sheet, "IfcEntitiesTable"),
        (selections, "IfcMaterialsTable"),
        (catalog, "MaterialCatalogTable"),
        (inventory, "InventoryTable"),
        (finances, "FinanceTenantTable"),
        (payments, "TenantPaymentsTable"),
        (operations, "OperationsTable"),
        (coverage, "CoverageTable"),
        (budget, "BudgetTable"),
        (apu, "ApuTable"),
        (schedule, "ScheduleTable"),
        (cashflow, "CashflowTable"),
        (curve, "SCurveTable"),
        (assumptions, "AssumptionsTable"),
        (price_sources, "PriceSourcesTable"),
        (scenarios, "PriceScenarioTable"),
    ):
        add_table(sheet, table_name)
    for sheet_name, table_name in (
        ("Mano de obra", "LaborTable"),
        ("Maquinaria", "EquipmentTable"),
        ("Suministros", "SuppliesTable"),
    ):
        add_table(workbook[sheet_name], table_name)

    header_fill = PatternFill("solid", fgColor="14563D")
    header_font = Font(color="FFFFFF", bold=True)
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2" if sheet.max_row > 1 else "A1"
        if sheet.max_row > 1 and sheet.title != "Resumen":
            if not sheet.tables:
                sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column in sheet.columns:
            values = [str(cell.value or "") for cell in list(column)[:1000]]
            width = min(max(max((len(value) for value in values), default=10) + 2, 12), 46)
            sheet.column_dimensions[get_column_letter(column[0].column)].width = width
    summary_sheet["A1"].font = Font(size=18, bold=True, color="14563D")
    summary_sheet["A6"].font = header_font
    summary_sheet["B6"].font = header_font
    summary_sheet["A6"].fill = header_fill
    summary_sheet["B6"].fill = header_fill
    workbook.calculation.fullCalcOnLoad = True
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
