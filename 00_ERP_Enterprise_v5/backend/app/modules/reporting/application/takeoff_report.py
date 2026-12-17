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

_CS05_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1] / "templates" / "Presupuesto_Casa_CS05.xlsx"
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
    budget_summary = (run.get("summary") or {}).get("budget") or {}
    is_generic_budget = budget_summary.get("proposal_type") == "IFC_QUANTITY_CATALOG_MATCH"
    if budget_lines is not None and not is_generic_budget:
        if cs05_inventory is None:
            raise ValueError("CS-05 budget reports require the source IFC inventory")
        return _build_cs05_template_workbook(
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

    if budget_lines is not None:
        _add_budget_sheets(workbook, budget_lines, run)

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


def _build_cs05_template_workbook(
    run: dict[str, Any],
    quantities: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    budget_lines: list[dict[str, Any]],
    inventory: dict[str, Any],
) -> bytes:
    from openpyxl import load_workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment

    workbook = load_workbook(_CS05_TEMPLATE_PATH)
    if workbook.sheetnames != [
        "Resumen", "Supuestos", "Presupuesto", "Cantidades_IFC",
        "Catalogo_usado", "Excluidos", "Alertas",
    ]:
        raise ValueError("CS-05 workbook template has an unexpected sheet layout")

    summary = workbook["Resumen"]
    assumptions = workbook["Supuestos"]
    budget = workbook["Presupuesto"]
    budget_summary = (run.get("summary") or {}).get("budget") or {}
    if len(budget_lines) > 86:
        raise ValueError("CS-05 workbook template supports at most 86 budget lines")

    expected_chapters = [
        str(summary.cell(row, 1).value)
        for row in range(26, 39)
        if summary.cell(row, 1).value
    ]
    chapter_positions = {chapter: index for index, chapter in enumerate(expected_chapters)}
    previous_position = -1
    for line in budget_lines:
        chapter = str(line.get("chapter") or "")
        if chapter not in chapter_positions:
            raise ValueError(f"CS-05 budget contains a chapter missing from the workbook: {chapter}")
        position = chapter_positions[chapter]
        if position < previous_position:
            raise ValueError("CS-05 budget lines are not ordered by the workbook's execution stages")
        previous_position = position

    def decimal_value(value: Any) -> Decimal:
        return Decimal(str(value or 0))

    def excel_number(value: Any) -> float | None:
        if value is None:
            return None
        return float(Decimal(str(value)))

    def total_quantity(predicate: Any) -> Decimal | None:
        matching = [line for line in budget_lines if predicate(line)]
        if not matching:
            return None
        return sum((decimal_value(line.get("work_quantity")) for line in matching), Decimal("0"))

    built_area = budget_summary.get("built_area_m2")
    lot_area = total_quantity(lambda line: line.get("code") == "REF-REPLANTEO")
    if lot_area is None:
        lot_area = budget_summary.get("lot_area_m2")
    wall_area = total_quantity(lambda line: line.get("code") == "REF-MO-MURO")
    structural_concrete = total_quantity(
        lambda line: line.get("chapter") == "03 Estructura (IFC)"
        and line.get("code") in {"CO-295", "CO-296"}
    )
    reinforcement = total_quantity(
        lambda line: line.get("chapter") == "03 Estructura (IFC)"
        and line.get("code") == "CO-297"
    )
    summary["A1"] = "Casa CS-05 · Vivienda de dos pisos · Presupuesto de ejecución por etapas"
    summary["A5"] = "Área construida residencial (firme PB + entrepiso), m²"
    summary["A2"] = re.sub(
        r"Generado \d{2}-\d{2}-\d{4}",
        f"Generado {date.today():%d-%m-%Y}",
        str(summary["A2"].value),
    ).replace(
        "Precios con IVA incluido (catálogo dic-2026)",
        "Precios según fuente y tratamiento fiscal indicado por partida",
    )
    if built_area is not None:
        summary["B5"] = excel_number(built_area)
    summary["B6"] = excel_number(lot_area)
    summary["B7"] = excel_number(wall_area)
    summary["B8"] = excel_number(structural_concrete)
    summary["B9"] = excel_number(reinforcement)
    if built_area is not None:
        breakdown = budget_summary.get("built_area_breakdown_m2") or {}
        summary["B5"].comment = Comment(
            "Área residencial = firme de planta baja + entrepiso. "
            f"Firme PB: {breakdown.get('planta_baja_firme', 0)} m²; "
            f"entrepiso: {breakdown.get('entrepiso', 0)} m²; "
            f"cochera separada: {breakdown.get('cochera_separada', 0)} m². "
            "Áreas medidas desde huellas geométricas IFC.",
            "CS-05 takeoff",
        )
    if lot_area is not None:
        summary["B6"].comment = Comment(
            f"Fuente: {budget_summary.get('lot_area_source') or 'cantidad de replanteo del IFC'}.",
            "CS-05 takeoff",
        )

    features = inventory.get("features") or []
    spaces_without_geometry = inventory.get("spaces_without_geometry") or []
    counts: dict[str, int] = {}
    for feature in features:
        entity_class = str(feature.get("entity_class") or "").upper()
        counts[entity_class] = counts.get(entity_class, 0) + 1
    storeys = sorted({
        str(item.get("storey") or "")
        for item in [*features, *spaces_without_geometry]
        if item.get("storey")
    })
    space_count = counts.get("IFCSPACE", 0) + len(spaces_without_geometry)
    inventory_summary = (
        "Inventario IFC: "
        f"{counts.get('IFCWALL', 0)} muros · "
        f"{counts.get('IFCCOLUMN', 0)} columnas · "
        f"{counts.get('IFCBEAM', 0)} vigas · "
        f"{counts.get('IFCWINDOW', 0)} ventanas · "
        f"{counts.get('IFCDOOR', 0)} puertas · "
        f"{counts.get('IFCSLAB', 0)} losas · "
        f"{space_count} {'espacio' if space_count == 1 else 'espacios'}"
        + (
            f" ({len(spaces_without_geometry)} sin geometría)"
            if spaces_without_geometry else ""
        )
        + (f" · niveles: {', '.join(storeys)}" if storeys else "")
    )
    summary.merge_cells("A10:E10")
    summary["A10"] = inventory_summary
    summary["A10"].alignment = Alignment(vertical="center", wrap_text=True)
    summary.row_dimensions[10].height = 30

    rates = budget_summary.get("aiu_rates") or {}
    for row, key in ((5, "administration"), (6, "contingency"), (7, "profit"), (8, "iva")):
        if rates.get(key) is not None:
            assumptions.cell(row, 2).value = excel_number(rates[key])
            note = f"Tasa del ruleset {run.get('ruleset_version')}: {float(rates[key]):.1%}."
            assumptions.cell(row, 3).value = (
                f"{note} El IVA se aplica sobre la utilidad."
                if key == "iva" else note
            )

    for row in range(5, 91):
        for column in range(1, 22):
            cell = budget.cell(row, column)
            if column not in {14, 18, 19, 20}:
                cell.value = None
            cell.comment = None

    for row, line in enumerate(budget_lines, start=5):
        values = {
            1: f"{int(line.get('line_number') or row - 4):03d}",
            2: line.get("chapter"),
            3: line.get("item"),
            4: line.get("code"),
            5: line.get("product"),
            6: line.get("brand") or "—",
            7: line.get("category") or "",
            8: line.get("line_type") or "",
            9: _cs05_price_origin(line),
            10: line.get("unit"),
            11: excel_number(line.get("work_quantity")),
            12: excel_number(line.get("waste_fraction")),
            13: "E" if "ceil" in str(line.get("rounding") or "").casefold() else "D",
            15: excel_number(line.get("unit_price_min")),
            16: excel_number(line.get("unit_price_average")),
            17: excel_number(line.get("unit_price_max")),
            21: line.get("rule_expression") or "",
        }
        for column, value in values.items():
            budget.cell(row, column).value = value
        source_ids = ", ".join(line.get("source_global_ids") or [])
        if source_ids or line.get("quantity_status") or line.get("rule_expression"):
            budget.cell(row, 11).comment = Comment(
                "\n".join(filter(None, (
                    f"Estado de cantidad: {line.get('quantity_status')}",
                    f"Regla: {line.get('rule_expression')}",
                    f"GlobalIds IFC: {source_ids}" if source_ids else "",
                ))),
                "CS-05 takeoff",
            )
        price_evidence = "\n".join(filter(None, (
            f"Fuente: {line.get('price_source_name')}",
            f"Referencia: {line.get('price_source_reference')}",
            f"Observado: {line.get('price_observed_on')}",
            f"Tratamiento fiscal: {line.get('tax_treatment')}",
            str(line.get("price_notes") or ""),
        )))
        if price_evidence:
            for column in (15, 16, 17):
                budget.cell(row, column).comment = Comment(price_evidence, "CS-05 takeoff")

    _populate_cs05_quantities(
        workbook["Cantidades_IFC"],
        features,
        spaces_without_geometry,
    )
    _populate_cs05_catalog(workbook["Catalogo_usado"], budget_lines)
    _populate_cs05_exclusions(workbook["Excluidos"], inventory.get("excluded") or [])
    _populate_cs05_alerts(
        workbook["Alertas"], run, budget_lines, budget_summary, quantities, comparisons,
        spaces_without_geometry,
    )
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _cs05_price_origin(line: dict[str, Any]) -> str:
    source = str(line.get("price_source") or "")
    if source == "CATALOG":
        name = str(line.get("price_source_name") or "fuente no registrada")
        treatment = str(line.get("tax_treatment") or "UNKNOWN").upper()
        tax_name = "IGV" if line.get("country_code") == "PE" else "IVA"
        tax_label = f"{tax_name} incluido" if treatment in {"INCLUDED", "INCLUIDO"} else "tratamiento fiscal por validar"
        return f"CATÁLOGO · {name} ({tax_label})"
    if source == "ESTIMATED":
        return "ESTIMADO (no está en catálogo)"
    return "SIN PRECIO (requiere especificación)"


def _populate_cs05_quantities(
    sheet: Any,
    features: list[dict[str, Any]],
    spaces_without_geometry: list[dict[str, Any]] | None = None,
) -> None:
    from openpyxl.comments import Comment

    prototypes = {
        "section": 4,
        "headers": 5,
        "data": 6,
    }
    styles = {
        key: [copy(sheet.cell(source_row, column)._style) for column in range(1, 8)]
        for key, source_row in prototypes.items()
    }
    heights = {
        key: sheet.row_dimensions[source_row].height
        for key, source_row in prototypes.items()
    }
    sheet.delete_rows(3, sheet.max_row - 2)
    sheet["A1"] = "Cantidades geométricas del IFC por etapa de medición"
    sheet["A2"] = (
        "Dimensiones derivadas de la representación IFC, convertidas a metros. "
        "Los elementos no modelados no se completan mediante conjeturas."
    )

    def number(feature: dict[str, Any], key: str) -> float | None:
        value = feature.get(key)
        return float(value) if value is not None else None

    def selected(entity: str) -> list[dict[str, Any]]:
        return sorted(
            (feature for feature in features if str(feature.get("entity_class", "")).upper() == entity),
            key=lambda feature: (
                str(feature.get("storey") or ""),
                str(feature.get("name") or ""),
                str(feature.get("global_id") or ""),
            ),
        )

    def wall_row(feature: dict[str, Any]) -> list[Any]:
        dimensions = [
            value for value in (number(feature, "dx"), number(feature, "dy"))
            if value is not None and value > 0
        ]
        thickness = min(dimensions) if dimensions else None
        volume = number(feature, "volume")
        gross_volume = number(feature, "gross_volume")
        net_area = volume / thickness if volume is not None and thickness else None
        gross_area = gross_volume / thickness if gross_volume is not None and thickness else None
        return [
            feature.get("name") or "Muro sin nombre",
            feature.get("storey") or "Nivel no especificado",
            feature.get("position") or "No especificado",
            thickness,
            gross_area if gross_volume is not None else None,
            net_area,
            volume,
        ]

    def slab_row(feature: dict[str, Any]) -> list[Any]:
        area = number(feature, "footprint_area")
        volume = number(feature, "volume")
        thickness = number(feature, "height")
        if not thickness and area and volume:
            thickness = volume / area
        return [feature.get("name") or "Losa sin nombre", feature.get("storey") or "", thickness, area, volume]

    def structural_row(feature: dict[str, Any]) -> list[Any]:
        return [
            feature.get("name") or feature.get("entity_class"),
            feature.get("storey") or "",
            number(feature, "dx"),
            number(feature, "dy"),
            number(feature, "height"),
            number(feature, "volume"),
        ]

    def space_row(feature: dict[str, Any]) -> list[Any]:
        return [
            feature.get("name") or "Espacio sin nombre",
            feature.get("storey") or "",
            number(feature, "footprint_area"),
            number(feature, "footprint_perimeter"),
        ]

    def opening_row(feature: dict[str, Any]) -> list[Any]:
        width = number(feature, "length")
        height = number(feature, "height")
        return [
            feature.get("name") or feature.get("entity_class"),
            feature.get("storey") or "",
            feature.get("material") or "No especificado",
            width,
            height,
            width * height if width is not None and height is not None else None,
        ]

    def simple_row(feature: dict[str, Any]) -> list[Any]:
        return [feature.get("name") or feature.get("entity_class"), feature.get("storey") or ""]

    def kitchen_row(feature: dict[str, Any]) -> list[Any]:
        return [
            feature.get("name") or "Cocina integral",
            feature.get("storey") or "",
            number(feature, "length"),
        ]

    groups = [
        ("Muros (IfcWall)", ["Nombre", "Nivel", "Posición", "Espesor m", "Área bruta m²", "Área neta m²", "Volumen m³"], selected("IFCWALL"), wall_row),
        ("Losas (IfcSlab)", ["Nombre", "Nivel", "Espesor m", "Área m²", "Volumen m³"], selected("IFCSLAB"), slab_row),
        ("Cubiertas (IfcRoof)", ["Nombre", "Nivel", "Material / sistema", "Área superficial m²", "Volumen m³"], selected("IFCROOF"), lambda f: [f.get("name") or "Cubierta sin nombre", f.get("storey") or "", f.get("material") or "No especificado", number(f, "surface_area"), number(f, "volume")]),
        ("Columnas (IfcColumn)", ["Nombre", "Nivel", "dx m", "dy m", "Alto m", "Volumen m³"], selected("IFCCOLUMN"), structural_row),
        ("Vigas (IfcBeam)", ["Nombre", "Nivel", "dx m", "dy m", "Alto m", "Volumen m³"], selected("IFCBEAM"), structural_row),
        (
            "Espacios (IfcSpace)",
            ["Nombre", "Nivel", "Área m²", "Perímetro m"],
            selected("IFCSPACE") + (spaces_without_geometry or []),
            space_row,
        ),
        ("Puertas (IfcDoor)", ["Nombre", "Nivel", "Material", "Ancho m", "Alto m", "Área vano m²"], selected("IFCDOOR"), opening_row),
        ("Ventanas (IfcWindow)", ["Nombre", "Nivel", "Ancho m", "Alto m", "Área vano m²"], selected("IFCWINDOW"), lambda f: [f.get("name") or "Ventana", f.get("storey") or "", number(f, "length"), number(f, "height"), number(f, "length") * number(f, "height") if number(f, "length") is not None and number(f, "height") is not None else None]),
        ("Aparatos sanitarios", ["Nombre", "Nivel"], selected("IFCSANITARYTERMINAL"), simple_row),
        ("Escalera (IfcStair)", ["Nombre", "Nivel", "dx m", "dy m", "Alto m", "Volumen m³"], selected("IFCSTAIR"), structural_row),
        ("Cocina integral", ["Nombre", "Nivel", "Longitud m"], [feature for feature in selected("IFCFURNITURE") if str(feature.get("name") or "").casefold() == "cocina integral"], kitchen_row),
    ]

    row_index = 4
    for group_index, (title, headers, records, row_builder) in enumerate(groups):
        if group_index:
            row_index += 1
        title_cell = sheet.cell(row_index, 1, title)
        title_cell._style = copy(styles["section"][0])
        sheet.row_dimensions[row_index].height = heights["section"]
        row_index += 1
        for column in range(1, 8):
            cell = sheet.cell(row_index, column)
            cell.value = headers[column - 1] if column <= len(headers) else None
            cell._style = copy(styles["headers"][column - 1])
        sheet.row_dimensions[row_index].height = heights["headers"]
        row_index += 1
        values = [row_builder(feature) for feature in records]
        if not values:
            values = [[f"No hay elementos {title.partition('(')[2].rstrip(')') if '(' in title else 'modelados'} en este IFC"]]
        for record_index, row_values in enumerate(values):
            for column in range(1, 8):
                cell = sheet.cell(row_index, column)
                cell.value = row_values[column - 1] if column <= len(row_values) else None
                cell._style = copy(styles["data"][column - 1])
            if record_index < len(records) and records[record_index].get("geometry_missing"):
                sheet.cell(row_index, 1).comment = Comment(
                    "El IfcSpace no declara representación geométrica; no se calcula su área ni perímetro.",
                    "CS-05 takeoff",
                )
            elif record_index < len(records) and records[record_index].get("global_id"):
                sheet.cell(row_index, 1).comment = Comment(
                    f"GlobalId IFC: {records[record_index]['global_id']}",
                    "CS-05 takeoff",
                )
            sheet.row_dimensions[row_index].height = heights["data"]
            row_index += 1


def _populate_cs05_catalog(sheet: Any, budget_lines: list[dict[str, Any]]) -> None:
    unique_lines: dict[str, dict[str, Any]] = {}
    for line in budget_lines:
        if line.get("price_source") == "CATALOG":
            unique_lines.setdefault(str(line.get("code") or ""), line)

    for row in range(5, sheet.max_row + 1):
        for column in range(1, 12):
            cell = sheet.cell(row, column)
            cell.value = None
            cell.comment = None
    for index, (code, line) in enumerate(unique_lines.items(), start=5):
        for column in range(1, 12):
            cell = sheet.cell(index, column)
            cell._style = copy(sheet.cell(5, column)._style)
        values = (
            code,
            line.get("product") or "",
            line.get("brand") or "—",
            line.get("unit") or "",
            line.get("unit_price_min"),
            line.get("unit_price_average"),
            line.get("unit_price_max"),
            _cs05_price_origin(line),
            line.get("category") or "",
            f"=SUMIFS(Presupuesto!$N$5:$N$90,Presupuesto!$D$5:$D$90,A{index})",
            f"=SUMIFS(Presupuesto!$S$5:$S$90,Presupuesto!$D$5:$D$90,A{index})",
        )
        for column, value in enumerate(values, start=1):
            sheet.cell(index, column).value = value


def _populate_cs05_exclusions(sheet: Any, excluded: list[dict[str, Any]]) -> None:
    for row in range(5, sheet.max_row + 1):
        for column in range(1, 5):
            sheet.cell(row, column).value = None
    rows = [
        [item.get("entity_class"), item.get("name"), item.get("storey"), item.get("count")]
        for item in excluded
    ] or [["—", "No se identificaron elementos fuera del costo en el inventario geométrico.", "", ""]]
    prototype_styles = [copy(sheet.cell(5, column)._style) for column in range(1, 5)]
    for row_index, values in enumerate(rows, start=5):
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_index, column)
            cell._style = copy(prototype_styles[column - 1])
            cell.value = value


def _populate_cs05_alerts(
    sheet: Any,
    run: dict[str, Any],
    budget_lines: list[dict[str, Any]],
    budget_summary: dict[str, Any],
    quantities: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    spaces_without_geometry: list[dict[str, Any]] | None = None,
) -> None:
    style_rows: dict[str, int] = {}
    for row in range(4, sheet.max_row + 1):
        status = str(sheet.cell(row, 1).value or "")
        if status in {"OK", "ATENCIÓN", "NO INCLUIDO"}:
            style_rows.setdefault(status, row)
    not_priced = [line for line in budget_lines if line.get("price_source") == "NO_PRICE"]
    estimated = [line for line in budget_lines if line.get("price_source") == "ESTIMATED"]
    conflicts = sum(row.get("status") == "conflict" for row in comparisons)
    run_id = str(run.get("id") or "")
    input_hash = str(run.get("input_sha256") or "")
    scope_gaps = ", ".join(budget_summary.get("scope_gaps") or []) or "ninguna registrada"
    coverage = budget_summary.get("scope_coverage") or {}
    alerts: list[tuple[str, str, str]] = [
        (
            "OK", "Trazabilidad IFC",
            f"Run {run_id} · Modelo {run.get('model_version_id')} · Revisión {run.get('cde_revision_id')} · SHA-256 {input_hash}",
        ),
        (
            "OK", "Motor y reglas",
            f"Motor {run.get('engine_version')} · Ruleset {run.get('ruleset_version')} · Costeo {run.get('costing_status')}",
        ),
        (
            "OK", "Metrados y etapas",
            f"{len(quantities)} cantidades IFC · {len(budget_lines)} partidas distribuidas en 13 capítulos de ejecución.",
        ),
        (
            "ATENCIÓN" if estimated else "OK", "Precios estimados",
            f"{len(estimated)} partidas con precio complementario estimado; validar con cotización antes de contratar.",
        ),
        (
            "ATENCIÓN" if not_priced else "OK", "Partidas sin precio",
            ", ".join(str(line.get("code")) for line in not_priced) if not_priced else "Ninguna.",
        ),
        (
            "ATENCIÓN" if not budget_summary.get("scope_complete") else "OK",
            "Alcance IFC", scope_gaps,
        ),
        (
            "ATENCIÓN" if conflicts else "OK", "Conflictos Qto/geometría",
            f"{conflicts} comparaciones en conflicto.",
        ),
        (
            "NO INCLUIDO", "Validación profesional",
            "Este presupuesto es preliminar y no sustituye el diseño, la revisión ni la aprobación del ingeniero responsable.",
        ),
    ]
    for label, status, count, conceptual, components, control in _scope_coverage_rows(coverage):
        alerts.append((
            "ATENCIÓN" if status not in {"MODELED", "MODELED_REQUIRES_REVIEW"} else "OK",
            f"Cobertura IFC · {label}",
            f"Estado: {status} · elementos/sistemas: {count} · conceptuales: {conceptual} · "
            f"componentes: {components} · control operativo: {control}.",
        ))
    if spaces_without_geometry:
        alerts.append((
            "ATENCIÓN",
            "Espacios sin geometría",
            f"{len(spaces_without_geometry)} espacios IFC identificados por nombre y nivel, "
            "sin representación para medir áreas o perímetros.",
        ))
    for issue in run.get("issues") or []:
        detail = issue.get("detail") or issue.get("reason") or issue.get("quantity_code") or ""
        if not detail:
            detail = json.dumps(issue, ensure_ascii=False, sort_keys=True, default=str)
        alerts.append(("ATENCIÓN", str(issue.get("code") or "Alerta IFC"), str(detail)))
    template_scope = sheet["C16"].value
    if template_scope:
        alerts.append(("NO INCLUIDO", "Fuera de alcance", str(template_scope)))

    for row in range(4, sheet.max_row + 1):
        for column in range(1, 4):
            sheet.cell(row, column).value = None
    fallback_style_row = style_rows.get("ATENCIÓN", style_rows.get("OK", 4))
    for row_index, values in enumerate(alerts, start=4):
        style_row = style_rows.get(values[0], fallback_style_row)
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_index, column)
            cell._style = copy(sheet.cell(style_row, column)._style)
            cell.value = value


def _add_budget_sheets(workbook: Any, budget_lines: list[dict[str, Any]], run: dict[str, Any]) -> None:
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill

    budget = workbook.create_sheet("Presupuesto")
    budget_summary = (run.get("summary") or {}).get("budget") or {}
    is_generic_budget = budget_summary.get("proposal_type") == "IFC_QUANTITY_CATALOG_MATCH"
    rates = budget_summary.get("aiu_rates") or {}
    default_rate = "0" if is_generic_budget else "0.08"
    scope_complete = budget_summary.get("scope_complete")
    scope_gaps = ", ".join(budget_summary.get("scope_gaps") or []) or "ninguna registrada"
    budget.append([
        "PRESUPUESTO PRELIMINAR IFC — costos directos"
        if is_generic_budget else "PRESUPUESTO DIAGNÓSTICO CS-05 — trazable por run",
    ])
    budget.merge_cells("A1:AA1")
    budget["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    budget["A1"].fill = PatternFill("solid", fgColor="17365D")
    budget.append([f"Estado de reglas: {budget_summary.get('ruleset_status', 'proposed')} — VALIDACIÓN PENDIENTE — no contractual"])
    budget.merge_cells("A2:X2")
    budget["A2"].font = Font(bold=True, color="9C0006")
    budget.append([
        f"Moneda: {budget_summary.get('currency', 'COP')} | País: {budget_summary.get('country_code', 'CO')} "
        f"| Líneas sin precio: {budget_summary.get('unpriced_lines', 0)} "
        f"| Alcance IFC completo: {'sí' if scope_complete else 'no'} | Brechas: {scope_gaps}"
    ])
    budget.merge_cells("A3:X3")

    budget.append([
        "Escenario", "Costo directo", "Administración", "Imprevistos", "Utilidad",
        "IVA sobre utilidad", "Total", "Total / m²",
    ])
    header_row = 4
    for cell in budget[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")

    chapters = sorted({str(line["chapter"]) for line in budget_lines})
    chapter_header = 9
    source_names = ("CATALOG", "ESTIMATED", "NO_PRICE")
    source_header = chapter_header + len(chapters) + 2
    detail_header = max(12, source_header + len(source_names) + 2)
    detail_first = detail_header + 1
    detail_last = detail_header + len(budget_lines)
    if not budget_lines:
        detail_last = detail_first
    subtotal_columns = {"min": "Q", "average": "R", "max": "S"}
    for index, scenario in enumerate(("min", "average", "max"), start=header_row + 1):
        source_column = subtotal_columns[scenario]
        budget.cell(index, 1, {"min": "Mínimo", "average": "Promedio", "max": "Máximo"}[scenario])
        budget.cell(index, 2, f"=SUM({source_column}{detail_first}:{source_column}{detail_last})")
        budget.cell(index, 3, f"=B{index}*'Supuestos'!$B$2")
        budget.cell(index, 4, f"=B{index}*'Supuestos'!$B$3")
        budget.cell(index, 5, f"=B{index}*'Supuestos'!$B$4")
        budget.cell(index, 6, f"=E{index}*'Supuestos'!$B$5")
        budget.cell(index, 7, f"=SUM(B{index}:F{index})")
        budget.cell(index, 8, f'=IFERROR(G{index}/\'Supuestos\'!$B$9,"")')

    budget.cell(chapter_header, 1, "Capítulo")
    for index, label in enumerate(("Mínimo", "Promedio", "Máximo", "Catálogo promedio", "Estimado promedio"), start=2):
        budget.cell(chapter_header, index, label)
    for cell in budget[chapter_header]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row_index, chapter in enumerate(chapters, start=chapter_header + 1):
        budget.cell(row_index, 1, chapter)
        for column, source_column in ((2, "Q"), (3, "R"), (4, "S")):
            budget.cell(row_index, column, f'=SUMIFS(${source_column}${detail_first}:${source_column}${detail_last},$B${detail_first}:$B${detail_last},$A{row_index})')
        budget.cell(row_index, 5, f'=SUMIFS($R${detail_first}:$R${detail_last},$B${detail_first}:$B${detail_last},$A{row_index},$H${detail_first}:$H${detail_last},"CATALOG")')
        budget.cell(row_index, 6, f'=SUMIFS($R${detail_first}:$R${detail_last},$B${detail_first}:$B${detail_last},$A{row_index},$H${detail_first}:$H${detail_last},"ESTIMATED")')

    budget.cell(source_header, 1, "Origen del precio")
    for column, label in enumerate(("Mínimo", "Promedio", "Máximo", "% del costo promedio tasado"), start=2):
        budget.cell(source_header, column, label)
    for cell in budget[source_header]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row_index, source in enumerate(source_names, start=source_header + 1):
        budget.cell(row_index, 1, source)
        for column, subtotal_column in ((2, "Q"), (3, "R"), (4, "S")):
            budget.cell(row_index, column, f'=SUMIFS(${subtotal_column}${detail_first}:${subtotal_column}${detail_last},$H${detail_first}:$H${detail_last},$A{row_index})')
        budget.cell(
            row_index,
            5,
            f'=IFERROR(C{row_index}/SUM(C{source_header + 1}:C{source_header + 2}),"")'
            if source != "NO_PRICE" else '=""',
        )
        budget.cell(row_index, 5).number_format = "0.00%"

    if chapters:
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = "Costo promedio por capítulo"
        chart.y_axis.title = "Capítulo"
        chart.x_axis.title = str(budget_summary.get("currency", "COP"))
        chart.add_data(Reference(budget, min_col=3, min_row=chapter_header, max_row=chapter_header + len(chapters)), titles_from_data=True)
        chart.set_categories(Reference(budget, min_col=1, min_row=chapter_header + 1, max_row=chapter_header + len(chapters)))
        chart.height = 9
        chart.width = 20
        budget.add_chart(chart, "H9")

    headers = [
        "Ítem", "Capítulo", "Partida", "Código", "Producto", "Marca", "Categoría",
        "Origen precio", "Tipo", "Unidad", "Cantidad obra", "% desperdicio",
        "Cantidad compra", "Precio mín", "Precio prom", "Precio máx",
        "Subtotal mín", "Subtotal prom", "Subtotal máx", "Regla / fórmula",
        "GlobalIds fuente", "Fuente de precio", "Fecha observación", "Tratamiento fiscal",
        "Notas de precio", "Estado cantidad", "Referencia origen",
    ]
    for column, label in enumerate(headers, start=1):
        budget.cell(detail_header, column, label)
        cell = budget.cell(detail_header, column)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="17365D")
    for row_index, line in enumerate(budget_lines, start=detail_first):
        values = [
            line.get("line_number"), line.get("chapter"), line.get("item"),
            line.get("code"), line.get("product"), line.get("brand"),
            line.get("category"), line.get("price_source"), line.get("line_type"),
            line.get("unit"), _number(line.get("work_quantity")), _number(line.get("waste_fraction")),
            None, _number(line.get("unit_price_min")),
            _number(line.get("unit_price_average")), _number(line.get("unit_price_max")),
            None, None, None, line.get("rule_expression"),
            json.dumps(line.get("source_global_ids") or [], ensure_ascii=False),
            line.get("price_source_name"), line.get("price_observed_on"),
            line.get("tax_treatment"), line.get("price_notes"),
            line.get("quantity_status"), line.get("price_source_reference"),
        ]
        for column, value in enumerate(values, start=1):
            budget.cell(row_index, column, value)
        budget.cell(
            row_index,
            13,
            f'=IF(K{row_index}="","",IF(OR(J{row_index}="m²",J{row_index}="m³",'
            f'J{row_index}="kg",J{row_index}="Metro",J{row_index}="Litro",'
            f'J{row_index}="ml",J{row_index}="m"),ROUND(K{row_index}*(1+L{row_index}),2),'
            f'ROUNDUP(K{row_index}*(1+L{row_index}),0)))',
        )
        for column, price_column in ((17, "N"), (18, "O"), (19, "P")):
            qty_column = "M"
            budget.cell(row_index, column, f'=IF(OR({price_column}{row_index}="",{qty_column}{row_index}=""),"",{price_column}{row_index}*{qty_column}{row_index})')
    budget.freeze_panes = f"A{detail_first}"
    budget.auto_filter.ref = f"A{detail_header}:AA{max(detail_header, detail_last)}"
    budget.sheet_view.showGridLines = False

    assumptions = workbook.create_sheet("Supuestos")
    assumptions.append([
        "Costos directos IFC; impuestos e indirectos no incluidos"
        if is_generic_budget else "Supuestos de costos e impuestos — reglas propuestas",
    ])
    assumptions.append(["Administración", float(rates.get("administration", default_rate))])
    assumptions.append(["Imprevistos", float(rates.get("contingency", "0" if is_generic_budget else "0.03"))])
    assumptions.append(["Utilidad", float(rates.get("profit", "0" if is_generic_budget else "0.05"))])
    assumptions.append([
        budget_summary.get("tax_label", "Impuestos no incluidos" if is_generic_budget else "IVA sobre utilidad"),
        float(rates.get("iva", "0" if is_generic_budget else "0.19")),
    ])
    assumptions.append(["Sello", "VALIDACIÓN PENDIENTE — reglas no aprobadas"])
    assumptions.append(["Precios de catálogo", "Incluyen impuesto cuando la fuente indica INCLUDED; consultar columna de tratamiento fiscal"])
    assumptions.append(["Cantidades derivadas", "Geometría IFC; no equivalen a Qto ni revisión profesional"])
    assumptions.append(["Área construida (m²)", _number(budget_summary.get("built_area_m2"))])
    assumptions["A1"].font = Font(bold=True, size=14, color="FFFFFF")
    assumptions["A1"].fill = PatternFill("solid", fgColor="17365D")
    for cell in assumptions[1]:
        cell.fill = PatternFill("solid", fgColor="17365D")
        cell.font = Font(bold=True, color="FFFFFF")
    for row in (2, 3, 4, 5):
        assumptions.cell(row, 2).number_format = "0.00%"
    assumptions.column_dimensions["A"].width = 38
    assumptions.column_dimensions["B"].width = 85
    for sheet in (budget, assumptions):
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=cell.column in {2, 3, 5, 20, 21, 22, 25, 26, 27})
    coverage = budget_summary.get("scope_coverage") or {}
    coverage_rows = _scope_coverage_rows(coverage)
    if coverage_rows:
        coverage_sheet = workbook.create_sheet("Cobertura IFC")
        coverage_sheet.append([
            f"Cobertura requerida · perfil {coverage.get('profile', 'IFC_MODEL_SCOPE')}",
        ])
        coverage_sheet.append([
            "Disciplina / alcance", "Estado", "Elementos / sistemas",
            "Sistemas conceptuales", "Componentes IFC", "Control operativo",
        ])
        for row in coverage_rows:
            coverage_sheet.append(row)
        coverage_sheet.append([
            "Nota", "Una propuesta conceptual no representa una red física ni habilita telemetría o control.",
            None, None, None, None,
        ])
        for cell in coverage_sheet[2]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="17365D")
        coverage_sheet.freeze_panes = "A3"
        coverage_sheet.auto_filter.ref = f"A2:F{2 + len(coverage_rows)}"
        coverage_sheet.column_dimensions["A"].width = 34
        coverage_sheet.column_dimensions["B"].width = 32
        for column in ("C", "D", "E", "F"):
            coverage_sheet.column_dimensions[column].width = 24
        for row in coverage_sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)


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
    if budget_lines is not None:
        budget_summary = (run.get("summary") or {}).get("budget") or {}
        is_generic_budget = budget_summary.get("proposal_type") == "IFC_QUANTITY_CATALOG_MATCH"
        currency = escape(str(budget_summary.get("currency", "COP")))
        country_code = str(budget_summary.get("country_code", "CO"))
        scenario_label = escape(str(budget_summary.get(
            "cost_summary_label",
            "Costo directo (impuestos e indirectos no incluidos)"
            if is_generic_budget else "Costo preliminar con AIU",
        )))
        tax_label = escape(str(budget_summary.get(
            "tax_label", "Impuestos no incluidos" if is_generic_budget else "IVA sobre utilidad",
        )))
        budget_title = (
            "Presupuesto preliminar IFC por cantidades — costos directos"
            if is_generic_budget else
            "Presupuesto diagnóstico CS-05 — no contractual"
            if country_code == "CO"
            else "Presupuesto preliminar Perú — recetas paramétricas no normativas"
        )
        chapters: dict[str, Decimal] = defaultdict(Decimal)
        price_sources: dict[str, Decimal] = defaultdict(Decimal)
        for line in budget_lines:
            subtotal = line.get("subtotal_average")
            if subtotal is not None:
                amount = Decimal(str(subtotal))
                chapters[str(line["chapter"])] += amount
                price_sources[str(line["price_source"])] += amount
        max_chapter = max(chapters.values(), default=Decimal("0"))
        chart_rows = []
        for chapter, amount in sorted(chapters.items()):
            width = int((amount / max_chapter * Decimal("640")) if max_chapter else 0)
            catalog_amount = sum(
                (Decimal(str(line.get("subtotal_average") or 0)) for line in budget_lines
                 if line["chapter"] == chapter and line["price_source"] == "CATALOG"),
                Decimal("0"),
            )
            estimated_amount = sum(
                (Decimal(str(line.get("subtotal_average") or 0)) for line in budget_lines
                 if line["chapter"] == chapter and line["price_source"] == "ESTIMATED"),
                Decimal("0"),
            )
            catalog_width = int((catalog_amount / max_chapter * Decimal("640")) if max_chapter else 0)
            estimated_width = int((estimated_amount / max_chapter * Decimal("640")) if max_chapter else 0)
            chart_rows.append(
                f'<g><text x="0" y="18">{escape(chapter)}</text>'
                f'<rect x="250" y="2" width="{catalog_width}" height="12" fill="#2878b5"/>'
                f'<rect x="{250 + catalog_width}" y="2" width="{estimated_width}" height="12" fill="#e69f00"/>'
                f'<text x="{260 + width}" y="14">{amount:,.2f}</text></g>'
            )
        chart_height = max(40, 20 + len(chart_rows) * 30)
        svg = (
            f'<svg viewBox="0 0 1000 {chart_height}" role="img" aria-label="Costo promedio por capítulo">'
            + "".join(
                f'<g transform="translate(0 {20 + index * 30})">{row}</g>'
                for index, row in enumerate(chart_rows)
            )
            + "</svg>"
        )
        table_rows = []
        for line in budget_lines:
            table_rows.append(
                "<tr>"
                + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in (
                    line.get("line_number"), line.get("chapter"), line.get("item"),
                    line.get("code"), line.get("product"), line.get("price_source"),
                    line.get("line_type"), line.get("unit"),
                    line.get("work_quantity"), line.get("waste_fraction"),
                    line.get("purchase_quantity"), line.get("unit_price_min"),
                    line.get("unit_price_average"), line.get("unit_price_max"),
                    line.get("subtotal_min"), line.get("subtotal_average"),
                    line.get("subtotal_max"), line.get("rule_expression"),
                    ", ".join(line.get("source_global_ids") or []),
                    line.get("price_source_name"), line.get("price_observed_on"),
                    line.get("tax_treatment"),
                    line.get("quantity_status"),
                    line.get("price_source_reference"),
                ))
                + "</tr>"
            )
        scenario_rows = []
        for label, key in (("Mínimo", "min"), ("Promedio", "average"), ("Máximo", "max")):
            scenario = (budget_summary.get("scenarios") or {}).get(key) or {}
            scenario_rows.append(
                "<tr>"
                + "".join(f"<td>{escape(str(value if value is not None else ''))}</td>" for value in (
                    label, scenario.get("direct"), scenario.get("administration"),
                    scenario.get("contingency"), scenario.get("profit"),
                    scenario.get("iva_on_profit"), scenario.get("total"),
                    scenario.get("total_per_m2"), currency,
                ))
                + "</tr>"
            )
        if is_generic_budget:
            scenario_values = (
                ("Mínimo", budget_summary.get("priced_subtotal_min")),
                ("Promedio", budget_summary.get("priced_subtotal_average")),
                ("Máximo", budget_summary.get("priced_subtotal_max")),
            )
            scenario_table = (
                f"<h3>{scenario_label} — {currency}</h3><div class=\"scroll\"><table>"
                "<thead><tr><th>Escenario</th><th>Costo directo tasado</th><th>Moneda</th></tr></thead><tbody>"
                + "".join(
                    "<tr>" + "".join(
                        f"<td>{escape(str(value if value is not None else ''))}</td>"
                        for value in (label, amount, currency)
                    ) + "</tr>"
                    for label, amount in scenario_values
                )
                + "</tbody></table></div>"
            )
            average_total = budget_summary.get("priced_subtotal_average")
            average_per_m2 = None
        else:
            scenario_table = f"""
<h3>Escenarios {scenario_label} — {currency}</h3><div class="scroll"><table><thead><tr>
<th>Escenario</th><th>Directo</th><th>Administración</th><th>Imprevistos</th>
<th>Utilidad</th><th>{tax_label}</th><th>Total</th><th>Total/m²</th><th>Moneda</th>
</tr></thead><tbody>{''.join(scenario_rows)}</tbody></table></div>"""
            average_scenario = (budget_summary.get("scenarios") or {}).get("average") or {}
            average_total = average_scenario.get("total")
            average_per_m2 = average_scenario.get("total_per_m2")
        catalog_share = budget_summary.get("catalog_share_percent", "0")
        estimated_share = budget_summary.get("estimated_share_percent", "0")
        built_area = budget_summary.get("built_area_m2")
        scope_complete = budget_summary.get("scope_complete")
        scope_gaps = ", ".join(budget_summary.get("scope_gaps") or []) or "ninguna registrada"
        coverage_rows = _scope_coverage_rows(budget_summary.get("scope_coverage"))
        coverage_table = ""
        if coverage_rows:
            coverage_table = (
                "<h3>Cobertura BIM, puertas, ventanas y disciplinas</h3>"
                "<div class=\"scroll\"><table><thead><tr>"
                "<th>Disciplina / alcance</th><th>Estado</th><th>Elementos / sistemas</th>"
                "<th>Conceptuales</th><th>Componentes IFC</th><th>Control operativo</th>"
                "</tr></thead><tbody>"
                + "".join(
                    "<tr>" + "".join(
                        f"<td>{escape(str(value))}</td>" for value in row
                    ) + "</tr>"
                    for row in coverage_rows
                )
                + "</tbody></table></div>"
                "<p>Una propuesta conceptual no representa una red física ni habilita telemetría o control.</p>"
            )
        budget_sections = f"""
<section><h2>{escape(budget_title)}</h2>
<div class="banner">Ruleset propuesto: {escape(str(budget_summary.get('ruleset_status', 'proposed')))}.
País: {escape(country_code)} · Moneda: {currency}.
Las cantidades paramétricas y los precios estimados requieren cotización y revisión profesional.
Líneas sin precio: {escape(str(budget_summary.get('unpriced_lines', 0)))}.
Alcance IFC completo: {escape('sí' if scope_complete else 'no')}. Brechas de alcance: {escape(scope_gaps)}.
Un presupuesto con precios asociados no significa que el modelo tenga todas las disciplinas ni que sus supuestos estén validados.</div>
<p>Participación del costo promedio tasado: catálogo {escape(str(catalog_share))}% ·
estimado {escape(str(estimated_share))}%. Valores de catálogo usan el rango conservado de la observación;
tratamiento fiscal se identifica por línea.</p>
<p>Área construida usada: {escape(str(built_area or 'no disponible'))} m² ·
costo promedio ({scenario_label}): {escape(str(average_total or 'no disponible'))} {currency} ·
costo promedio por m²: {escape(str(average_per_m2 or 'no disponible'))} {currency}/m².</p>
<div class="scroll">{svg}</div>
{coverage_table}
{scenario_table}
<h3>Partidas, precios y trazabilidad</h3><div class="scroll"><table><thead><tr>
<th>Ítem</th><th>Capítulo</th><th>Partida</th><th>Código</th><th>Producto</th>
<th>Fuente precio</th><th>Tipo</th><th>Unidad</th><th>Cant. obra</th><th>Desperdicio</th>
<th>Cant. compra</th><th>Precio mín</th><th>Precio prom</th><th>Precio máx</th>
<th>Subtotal mín</th><th>Subtotal prom</th><th>Subtotal máx</th><th>Regla/fórmula</th>
<th>GlobalIds</th><th>Fuente</th><th>Fecha</th><th>Impuesto</th>
<th>Estado cantidad</th><th>Referencia fuente</th>
</tr></thead><tbody>{''.join(table_rows)}</tbody></table></div>
<p>Origen del precio: catálogo {price_sources.get('CATALOG', Decimal('0')):,.2f} {currency};
estimado {price_sources.get('ESTIMATED', Decimal('0')):,.2f} {currency}.
Los valores proyectados no son precios de mercado observados.</p>
<p>No incluye lote, diseños/licencias, electrodomésticos, mobiliario, calentador,
paisajismo, equipos, acometidas a redes públicas, comunicaciones ni escombros.</p></section>"""
    report_scope = (
        "El informe combina cantidades IFC Qto y mediciones geométricas con un presupuesto diagnóstico separado. "
        "Cada línea conserva su estado de cantidad, origen de precio, regla y GlobalIds fuente."
        if budget_lines is not None
        else "El informe presenta únicamente cantidades IFC Qto y mediciones geométricas trazables. "
        "No infiere precios, materiales, partidas, desperdicios ni instalaciones no modeladas."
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
