from io import BytesIO

from openpyxl import Workbook
import pytest

from backend.app.modules.construction_catalog.imports import (
    parse_construction_catalog_workbook,
)


HEADERS = [
    "País",
    "Moneda",
    "Código",
    "Producto y descripción técnica",
    "Marca / referencia",
    "Unidad",
    "Mínimo",
    "Máximo",
    "Promedio",
    "Fuente / estado",
    "Categoría",
]


def _catalog_workbook(minimum=10, maximum=20, average=15):
    workbook = Workbook()
    colombia = workbook.active
    colombia.title = "Colombia"
    peru = workbook.create_sheet("Perú")
    for sheet, country, currency, code, source, tax in (
        (colombia, "Colombia", "COP", "CO-001", "Retail CO", "IVA 19%"),
        (peru, "Perú", "PEN", "PE-001", "Retail PE", "IGV 18%"),
    ):
        sheet.append([f"Catálogo — {country}"])
        sheet.append([f"Actualizado: Diciembre 2026 | {tax} incluido"])
        sheet.append([])
        sheet.append(HEADERS)
        sheet.append([
            country, currency, code, "Cemento de prueba", "Marca prueba",
            "Bulto", minimum, maximum, average, source, "Cementos",
        ])
        sheet.append(["TOTAL", currency, 1, "Ítems", None, None, 10, 20, 15, None, None])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_catalog_import_preserves_country_brand_source_price_range_and_period():
    rows = parse_construction_catalog_workbook(
        "catalog.xlsx",
        _catalog_workbook(),
    )

    assert len(rows) == 2
    row_number, colombia = rows[0]
    assert row_number == 1
    assert colombia["country_code"] == "CO"
    assert colombia["currency"] == "COP"
    assert colombia["brand_reference"] == "Marca prueba"
    assert colombia["source_name"] == "Retail CO"
    assert colombia["source_type"] == "PUBLIC_INDEX"
    assert colombia["observed_on"].isoformat() == "2026-12-01"
    assert colombia["tax_treatment"] == "INCLUDED"
    assert colombia["notes"].startswith("Mínimo=10 Máximo=20 Promedio=15")
    assert rows[1][1]["country_code"] == "PE"
    assert rows[1][1]["currency"] == "PEN"


def test_catalog_import_rejects_inconsistent_price_ranges():
    with pytest.raises(ValueError, match="minimum <= average <= maximum"):
        parse_construction_catalog_workbook(
            "catalog.xlsx",
            _catalog_workbook(minimum=20, maximum=10, average=15),
        )


def test_catalog_import_requires_both_country_sheets():
    workbook = Workbook()
    workbook.active.title = "Colombia"
    output = BytesIO()
    workbook.save(output)

    with pytest.raises(ValueError, match="Colombia and Peru"):
        parse_construction_catalog_workbook("catalog.xlsx", output.getvalue())
