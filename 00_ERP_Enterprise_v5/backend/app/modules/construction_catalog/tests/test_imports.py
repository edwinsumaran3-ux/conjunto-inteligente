import io
from datetime import date

from openpyxl import Workbook
import pytest

from backend.app.modules.construction_catalog.imports import parse_tabular_file


PRICE_HEADERS = {
    "material_code",
    "country_code",
    "currency",
    "unit_price",
    "source_type",
    "source_name",
    "observed_on",
    "tax_treatment",
}


def test_csv_import_accepts_utf8_bom_and_semicolon_delimiter():
    content = (
        "\ufeffmaterial_code;country_code;currency;unit_price;source_type;"
        "source_name;observed_on;tax_treatment\n"
        "CONC-01;CO;COP;125000.25;SUPPLIER_QUOTE;Proveedor;2026-12-01;EXCLUDED\n"
    ).encode("utf-8")

    rows = parse_tabular_file(
        "prices.csv",
        content,
        PRICE_HEADERS,
        PRICE_HEADERS,
    )

    assert rows == [
        (
            2,
            {
                "material_code": "CONC-01",
                "country_code": "CO",
                "currency": "COP",
                "unit_price": "125000.25",
                "source_type": "SUPPLIER_QUOTE",
                "source_name": "Proveedor",
                "observed_on": "2026-12-01",
                "tax_treatment": "EXCLUDED",
            },
        )
    ]


def test_xlsx_import_normalizes_excel_dates():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(sorted(PRICE_HEADERS))
    sheet.append([
        date(2026, 12, 1) if column == "observed_on" else "value"
        for column in sorted(PRICE_HEADERS)
    ])
    buffer = io.BytesIO()
    workbook.save(buffer)

    rows = parse_tabular_file(
        "prices.xlsx",
        buffer.getvalue(),
        PRICE_HEADERS,
        PRICE_HEADERS,
    )

    assert rows[0][0] == 2
    assert set(rows[0][1]) == PRICE_HEADERS
    assert rows[0][1]["observed_on"] == "2026-12-01"


def test_import_rejects_unexpected_columns_instead_of_silently_ignoring():
    content = (
        "material_code,country_code,currency,unit_price,source_type,source_name,"
        "observed_on,tax_treatment,unexpected\n"
        "CONC-01,CO,COP,5,SUPPLIER_QUOTE,Proveedor,2026-12-01,UNKNOWN,ignored\n"
    ).encode()

    with pytest.raises(ValueError, match="unknown columns: unexpected"):
        parse_tabular_file("prices.csv", content, PRICE_HEADERS, PRICE_HEADERS)
