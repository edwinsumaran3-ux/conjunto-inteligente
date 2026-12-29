from __future__ import annotations

import json
import re
from collections import defaultdict
from copy import copy
from datetime import date
from decimal import Decimal
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Any

_SAP_MASTER_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1] / "templates" / "SAP_Obra_Maestro.xlsx"
)


def _text(cell: Any, value: Any) -> None:
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def _number(value: Any) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def _scope_coverage_rows(coverage: dict[str, Any] | None) -> list[tuple[str, str, int, int, int, str]]:
    if not coverage:
        return []
    rows = []
    for opening in (coverage.get("openings") or {}).values():
        rows.append((
            str(opening.get("label") or "Abertura"),
            str(opening.get("status") or "UNKNOWN"),
            int(opening.get("element_count") or 0),
            0, 0, "No aplica",
        ))
    for system in (coverage.get("systems") or {}).values():
        rows.append((
            str(system.get("label") or "Sistema"),
            str(system.get("status") or "UNKNOWN"),
            int(system.get("system_count") or 0),
            int(system.get("conceptual_system_count") or 0),
            int(system.get("component_count") or 0),
            "No" if not system.get("control_ready") else "Sí",
        ))
    return rows


def build_takeoff_workbook(
    run: dict[str, Any],
    quantities: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    budget_lines: list[dict[str, Any]] | None = None,
    cs05_inventory: dict[str, Any] | None = None,
) -> bytes:
    if budget_lines is not None:
        if cs05_inventory is None:
            raise ValueError("SAP-Obra exports require the source IFC inventory")
        return _build_sap_master_workbook(
            run, quantities, comparisons, budget_lines, cs05_inventory,
        )

    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Resumen"
    summary.append(["METRADO BIM — INFORME TRAZABLE"])
    summary["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    summary["A1"].fill = PatternFill("solid", fgColor="17365D")
    summary.merge_cells("A1:D1")
    metadata = [
        ("Run ID", run["id"]),
        ("Modelo", run["model_version_id"]),
        ("Revisión CDE", run["cde_revision_id"]),
        ("IFC SHA-256", run["input_sha256"]),
        ("Salida SHA-256", run["output_sha256"]),
        ("Motor", run["engine_version"]),
        ("Reglaset", run["ruleset_version"]),
        ("Estado del run", run["status"]),
        ("Estado contractual", run["contract_status"]),
        ("Costeo", run["costing_status"]),
        ("Cantidades registradas", len(quantities)),
        ("Comparaciones Qto/geometría", len(comparisons)),
        ("Conflictos de comparación", sum(row["status"] == "conflict" for row in comparisons)),
    ]
    for row_index, (label, value) in enumerate(metadata, start=3):
        _text(summary.cell(row_index, 1), label)
        _text(summary.cell(row_index, 2), value)
    summary["A13"].font = Font(bold=True)
    summary["B13"].font = Font(bold=True)

    detail = workbook.create_sheet("Metrados")
    headers = [
        "GlobalId", "ExpressID", "Entidad IFC", "Código cantidad", "Magnitud",
        "Valor", "Unidad SI", "Método", "Estado", "Comparación Qto/geom.", "Evidencia",
    ]
    detail.append(headers)
    for cell in detail[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row in quantities:
        detail.append([
            row["global_id"], row["express_id"], row["entity_class"],
            row["quantity_code"], row["magnitude"], row["value"], row["unit"],
            row["method"], row["status"], row.get("comparison_status", "not_applicable"),
            json.dumps(row["evidence"], ensure_ascii=False, sort_keys=True),
        ])
        for cell in detail[detail.max_row]:
            if cell.column != 6:
                _text(cell, cell.value)
    detail.freeze_panes = "A2"
    detail.auto_filter.ref = detail.dimensions

    comparison_sheet = workbook.create_sheet("Comparaciones")
    comparison_sheet.append([
        "GlobalId", "ExpressID", "Código", "Magnitud", "Unidad", "Qto",
        "Geometría", "Delta relativo", "Umbral", "Estado", "Motivo",
    ])
    for cell in comparison_sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row in comparisons:
        comparison_sheet.append([
            row["global_id"], row["express_id"], row["quantity_code"],
            row["magnitude"], row["unit"], row["qto_value"],
            row["geometry_value"], row["relative_delta"], row["threshold"],
            row["status"], row["reason"],
        ])
        for cell in comparison_sheet[comparison_sheet.max_row]:
            _text(cell, cell.value)
    comparison_sheet.freeze_panes = "A2"
    comparison_sheet.auto_filter.ref = comparison_sheet.dimensions

    issues = run.get("issues") or []
    alerts = workbook.create_sheet("Alertas")
    alerts.append(["Código", "GlobalId", "ExpressID", "Detalle"])
    for cell in alerts[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="9C0006")
    for issue in issues:
        detail_value = issue.get("detail") or issue.get("relative_delta") or issue.get("quantity_code") or ""
        alerts.append([issue["code"], issue.get("global_id"), issue.get("express_id"), detail_value])
        for cell in alerts[alerts.max_row]:
            _text(cell, cell.value)
    alerts.freeze_panes = "A2"
    alerts.auto_filter.ref = alerts.dimensions

    aggregate = defaultdict(Decimal)
    for row in quantities:
        key = (row["quantity_code"], row["unit"], row["method"], row["status"])
        aggregate[key] += Decimal(str(row["value"]))
    summary.append([])
    start_row = summary.max_row + 1
    summary.append(["Código cantidad", "Unidad", "Método", "Estado", "Total"])
    for cell in summary[start_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    quantity_end = len(quantities) + 1
    for key in sorted(aggregate):
        summary.append(list(key) + [None])
        target_row = summary.max_row
        summary.cell(target_row, 5).value = (
            f'=SUMIFS(Metrados!$F$2:$F${quantity_end},'
            f'Metrados!$D$2:$D${quantity_end},A{target_row},'
            f'Metrados!$G$2:$G${quantity_end},B{target_row},'
            f'Metrados!$H$2:$H${quantity_end},C{target_row},'
            f'Metrados!$I$2:$I${quantity_end},D{target_row})'
        )
    if aggregate:
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = "Cantidades por código y unidad"
        chart.y_axis.title = "Código / método / estado"
        chart.x_axis.title = "Total en unidad indicada"
        data = Reference(summary, min_col=5, min_row=start_row, max_row=summary.max_row)
        categories = Reference(summary, min_col=1, max_col=4, min_row=start_row + 1, max_row=summary.max_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(categories)
        chart.height = 8
        chart.width = 18
        summary.add_chart(chart, "G3")

    for sheet in workbook.worksheets:
        sheet.sheet_view.showGridLines = False
        for column_index, column in enumerate(sheet.columns, start=1):
            letter = get_column_letter(column_index)
            width = min(max(max(len(str(cell.value or "")) for cell in column) + 2, 12), 48)
            sheet.column_dimensions[letter].width = width
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=cell.column in {1, 4, 11})

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_sap_master_workbook(
    run: dict[str, Any],
    quantities: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    budget_lines: list[dict[str, Any]],
    inventory: dict[str, Any],
) -> bytes:
    """Export IFC evidence into the reusable SAP-Obra master format.

    The native PRESUPUESTO worksheet remains the project's workbook budget.
    IFC omissions are written to RESERVADOS and never enter a cost formula.
    """
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    workbook = load_workbook(_SAP_MASTER_TEMPLATE_PATH)
    for name in ("IFC_GEOMETRIA", "IFC_METRADOS", "IFC_COMPARACIONES", "IFC_AUDITORIA"):
        if name in workbook.sheetnames:
            del workbook[name]

    navy = "17365D"
    yellow = "FFF2CC"

    def create_sheet(name: str, title: str, subtitle: str, headers: list[str]) -> Any:
        sheet = workbook.create_sheet(name)
        sheet.sheet_view.showGridLines = False
        sheet.append([title])
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        sheet["A1"].font = Font(bold=True, size=14, color="FFFFFF")
        sheet["A1"].fill = PatternFill("solid", fgColor=navy)
        sheet.append([subtitle])
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
        sheet["A2"].alignment = Alignment(wrap_text=True, vertical="top")
        sheet.append(headers)
        for cell in sheet[3]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=navy)
        sheet.freeze_panes = "A4"
        sheet.auto_filter.ref = f"A3:{sheet.cell(3, len(headers)).coordinate}3"
        return sheet

    project = inventory.get("project") or {}
    project_name = str(project.get("name") or "").strip()
    if "PROYECTO" in workbook.sheetnames and project_name:
        workbook["PROYECTO"]["B21"] = project_name
        workbook["INICIO"]["A1"] = f"SAP DE OBRA · {project_name}"
    workbook["INICIO"]["A2"] = (
        "PLANTILLA UNIVERSAL · hasta 10 pisos. Los datos precargados son REFERENCIALES; "
        "valide y reemplace cada dato para el proyecto antes de usar cantidades o costos. "
        f"Run IFC: {run.get('id')}."
    )

    features = inventory.get("features") or []
    geometry_headers = [
        "GlobalId", "ExpressID", "Entidad IFC", "Nombre", "Nivel", "Material",
        "X mín. m", "X máx. m", "Y mín. m", "Y máx. m", "Z mín. m", "Z máx. m",
        "Largo m", "Ancho m", "Alto m", "Área huella m²", "Área superficial m²",
        "Volumen neto m³", "Volumen bruto m³", "Qto largo", "Qto área", "Qto volumen",
        "Origen", "Clasificación", "Estado geometría", "Estado dimensiones",
        "Elegibilidad presupuesto", "Revisión profesional",
    ]
    geometry = create_sheet(
        "IFC_GEOMETRIA", "GEOMETRÍA Y TRAZABILIDAD IFC",
        "Datos observados en el IFC de este run; no constituyen diseño ni aprobación para construir.",
        geometry_headers,
    )
    for feature in features:
        geometry.append([
            feature.get("global_id"), feature.get("express_id"), feature.get("entity_class"),
            feature.get("name"), feature.get("storey"), feature.get("material"),
            feature.get("x_min"), feature.get("x_max"), feature.get("y_min"), feature.get("y_max"),
            feature.get("z_min"), feature.get("z_max"), feature.get("length"), feature.get("dx"),
            feature.get("height"), feature.get("footprint_area"), feature.get("surface_area"),
            feature.get("volume"), feature.get("gross_volume"), feature.get("qto_length"),
            feature.get("qto_area"), feature.get("qto_volume"), feature.get("source_origin"),
            feature.get("classification_status"), feature.get("geometry_status"),
            feature.get("dimension_status"), feature.get("budget_eligibility"),
            feature.get("requires_professional_review"),
        ])

    measured = create_sheet(
        "IFC_METRADOS", "METRADOS IFC TRAZABLES",
        "Cantidades del run, separadas del presupuesto contractual y sujetas a revisión.",
        ["GlobalId", "ExpressID", "Entidad IFC", "Código", "Magnitud", "Valor", "Unidad SI", "Método", "Estado", "Comparación", "Evidencia"],
    )
    for item in quantities:
        measured.append([
            item.get("global_id"), item.get("express_id"), item.get("entity_class"),
            item.get("quantity_code"), item.get("magnitude"), item.get("value"), item.get("unit"),
            item.get("method"), item.get("status"), item.get("comparison_status"),
            json.dumps(item.get("evidence") or {}, ensure_ascii=False, sort_keys=True, default=str),
        ])

    compared = create_sheet(
        "IFC_COMPARACIONES", "COMPARACIÓN QTO Y GEOMETRÍA",
        "Las discrepancias requieren resolución antes de aceptar cantidades.",
        ["GlobalId", "ExpressID", "Código", "Magnitud", "Unidad", "Qto IFC", "Geometría", "Delta relativo", "Umbral", "Estado", "Motivo"],
    )
    for item in comparisons:
        compared.append([
            item.get("global_id"), item.get("express_id"), item.get("quantity_code"),
            item.get("magnitude"), item.get("unit"), item.get("qto_value"),
            item.get("geometry_value"), item.get("relative_delta"), item.get("threshold"),
            item.get("status"), item.get("reason"),
        ])

    reserved = workbook["RESERVADOS"]
    if reserved.max_row < 4:
        reserved.append([None, None, "RESERVADO", None, None, None, 0, "NO"])
    else:
        reserved.delete_rows(4, max(1, reserved.max_row - 3))
    for line in budget_lines:
        eligibility = str(line.get("budget_eligibility") or "").upper()
        review = bool(line.get("requires_professional_review"))
        unpriced = str(line.get("price_source") or "").upper() == "NO_PRICE"
        excluded = "excluded" in str(line.get("line_type") or "").lower()
        if not (unpriced or excluded or review or (eligibility and eligibility != "ELIGIBLE")):
            continue
        why = str(line.get("price_notes") or line.get("quantity_status") or "").strip()
        if not why:
            why = "Sin precio aprobado o pendiente de clasificación/revisión profesional."
        condition = "Aportar precio y soporte" if unpriced else "Resolver clasificación y revisión profesional"
        reserved.append([
            line.get("code"), line.get("item") or line.get("product"), "RESERVADO",
            why, condition, ", ".join(line.get("source_global_ids") or []), 0, "NO",
        ])
    for row in reserved.iter_rows(min_row=4, max_row=reserved.max_row):
        for cell in row:
            cell.fill = PatternFill("solid", fgColor=yellow)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    reserved.auto_filter.ref = f"A3:H{max(3, reserved.max_row)}"

    audit = create_sheet(
        "IFC_AUDITORIA", "AUDITORÍA DEL RUN IFC",
        "La hoja PRESUPUESTO conserva el formato SAP de Obra. Sus datos de plantilla son referenciales; "
        "este exportador no crea una pestaña de presupuesto IFC genérico.",
        ["Tipo", "Estado", "Elemento", "GlobalId", "Detalle"],
    )
    audit_rows = [
        ["Plantilla", "REFERENCIAL", "SAP de Obra", "", "Validar todos los datos de ejemplo antes de usarlos."],
        ["Run", run.get("status"), "Estado", "", f"Run ID: {run.get('id')} · Ruleset: {run.get('ruleset_version')}"],
        ["Reservados", "NO SUMADOS", "Omisiones", "", f"Ver RESERVADOS; {max(0, reserved.max_row - 3)} fila(s) registradas."],
    ]
    for item in run.get("issues") or []:
        audit_rows.append(["Incidencia", item.get("severity") or item.get("code"), item.get("express_id"), item.get("global_id"), item.get("detail") or item.get("code")])
    for row in audit_rows:
        audit.append(row)

    for sheet in (geometry, measured, compared, audit):
        sheet.auto_filter.ref = f"A3:{sheet.cell(3, sheet.max_column).coordinate}{max(3, sheet.max_row)}"
        for row in sheet.iter_rows(min_row=4):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_takeoff_html(
    run: dict[str, Any],
    quantities: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    budget_lines: list[dict[str, Any]] | None = None,
) -> bytes:
    issues = run.get("issues") or []
    rows = []
    for row in quantities:
        rows.append(
            "<tr>"
            + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in (
                row["global_id"], row["entity_class"], row["quantity_code"],
                row["value"], row["unit"], row["method"], row["status"],
            ))
            + "</tr>"
        )
    comparison_rows = []
    for row in comparisons:
        comparison_rows.append(
            "<tr>"
            + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in (
                row["global_id"], row["quantity_code"], row["qto_value"],
                row["geometry_value"], row["relative_delta"], row["threshold"], row["status"],
            ))
            + "</tr>"
        )
    issue_rows = [
        "<tr>"
        + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in (
            issue["code"], issue.get("global_id"), issue.get("express_id"),
            issue.get("detail") or issue.get("relative_delta") or issue.get("quantity_code"),
        ))
        + "</tr>"
        for issue in issues
    ]
    budget_sections = ""
    report_scope = (
        "El informe presenta cantidades IFC Qto y mediciones geometricas trazables. "
        "No infiere precios. "
        "El presupuesto se diligencia en la plantilla maestra SAP de Obra; "
        "las omisiones se registran en RESERVADOS y no se suman."
    )
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de metrado BIM</title><style>
body{{font:14px/1.5 system-ui,sans-serif;margin:2rem;color:#17212b}}h1,h2{{color:#17365d}}
.banner{{padding:1rem;background:#fff3cd;border-left:5px solid #d39e00;font-weight:700}}
.meta{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:.5rem}}
.meta div{{padding:.5rem;background:#f3f6f9;overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%;margin:1rem 0}}
th,td{{border:1px solid #cbd5df;padding:.4rem;text-align:left;overflow-wrap:anywhere}}th{{background:#17365d;color:white}}
section{{margin-top:2rem}}.scroll{{overflow:auto}}small{{color:#4b5563}}</style></head>
<body><h1>Informe de metrado BIM</h1>
<div class="banner">VALIDACIÓN PENDIENTE — no es presupuesto contractual ni certificación profesional.</div>
<section><h2>Trazabilidad</h2><div class="meta">
<div><b>Run:</b> {escape(str(run["id"]))}</div>
<div><b>Revisión CDE:</b> {escape(str(run["cde_revision_id"]))}</div>
<div><b>IFC SHA-256:</b> {escape(str(run["input_sha256"]))}</div>
<div><b>Salida SHA-256:</b> {escape(str(run["output_sha256"]))}</div>
<div><b>Motor / reglas:</b> {escape(str(run["engine_version"]))} / {escape(str(run["ruleset_version"]))}</div>
<div><b>Estado:</b> {escape(str(run["status"]))}</div>
<div><b>Costeo:</b> {escape(str(run["costing_status"]))}</div>
</div><p>{escape(report_scope)}</p></section>
<section><h2>Cantidades ({len(quantities)})</h2><div class="scroll"><table><thead><tr>
<th>GlobalId</th><th>Entidad</th><th>Código</th><th>Valor</th><th>Unidad</th><th>Método</th><th>Estado</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>
<section><h2>Comparaciones Qto vs geometría ({len(comparisons)})</h2><div class="scroll"><table><thead><tr>
<th>GlobalId</th><th>Código</th><th>Qto</th><th>Geometría</th><th>Delta relativo</th><th>Umbral</th><th>Estado</th>
</tr></thead><tbody>{''.join(comparison_rows)}</tbody></table></div></section>
<section><h2>Alertas ({len(issues)})</h2><div class="scroll"><table><thead><tr>
<th>Código</th><th>GlobalId</th><th>ExpressID</th><th>Detalle</th>
</tr></thead><tbody>{''.join(issue_rows)}</tbody></table></div></section>
{budget_sections}
<small>Los totales agregados respetan cantidad, unidad, método y estado; no se suman magnitudes incompatibles.</small>
</body></html>"""
    return html.encode("utf-8")
