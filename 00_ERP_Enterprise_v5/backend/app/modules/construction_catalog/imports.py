from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import PurePath
import re
from typing import Any
import unicodedata
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
CATALOG_HEADER_ROW = 4
CATALOG_COLUMN_NAMES = (
    "pais",
    "moneda",
    "codigo",
    "producto y descripcion tecnica",
    "marca / referencia",
    "unidad",
    "minimo",
    "maximo",
    "promedio",
    "fuente / estado",
    "categoria",
)
SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


def parse_tabular_file(
    filename: str,
    content: bytes,
    required_headers: set[str],
    allowed_headers: set[str],
) -> list[tuple[int, dict[str, Any]]]:
    if not content:
        raise ValueError("The uploaded file is empty")
    if len(content) > MAX_IMPORT_BYTES:
        raise OverflowError("The uploaded file exceeds 10 MiB")

    extension = PurePath(filename).suffix.lower()
    if extension == ".csv":
        rows = _read_csv(content)
    elif extension == ".xlsx":
        rows = _read_xlsx(content)
    else:
        raise ValueError("Only .csv and .xlsx files are supported")

    if not rows:
        raise ValueError("The file contains no data rows")
    if len(rows) > MAX_IMPORT_ROWS:
        raise OverflowError(f"The file exceeds the {MAX_IMPORT_ROWS}-row limit")

    headers = set(rows[0][1])
    missing = required_headers - headers
    unknown = headers - allowed_headers
    if missing or unknown:
        details = []
        if missing:
            details.append("missing columns: " + ", ".join(sorted(missing)))
        if unknown:
            details.append("unknown columns: " + ", ".join(sorted(unknown)))
        raise ValueError("; ".join(details))
    return rows


def parse_construction_catalog_workbook(
    filename: str,
    content: bytes,
) -> list[tuple[int, dict[str, Any]]]:
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("Construction catalog import requires an .xlsx workbook")
    if not content:
        raise ValueError("The uploaded file is empty")
    if len(content) > MAX_IMPORT_BYTES:
        raise OverflowError("The uploaded file exceeds 10 MiB")

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, OSError) as exc:
        raise ValueError("XLSX workbook is invalid or unreadable") from exc

    expected_sheets = {"colombia": "CO", "peru": "PE"}
    sheets = {
        _normalize_catalog_text(sheet.title): sheet
        for sheet in workbook.worksheets
        if _normalize_catalog_text(sheet.title) in expected_sheets
    }
    if set(sheets) != set(expected_sheets):
        workbook.close()
        raise ValueError("Workbook must contain Colombia and Peru product sheets")

    output: list[tuple[int, dict[str, Any]]] = []
    seen_codes: set[tuple[str, str]] = set()
    try:
        for sheet_name, country_code in expected_sheets.items():
            sheet = sheets[sheet_name]
            rows = sheet.iter_rows(values_only=True)
            title = next(rows, None)
            period_row = next(rows, None)
            next(rows, None)
            header = next(rows, None)
            if not title or not period_row or not header:
                raise ValueError(f"{sheet.title}: catalog title, period, or header is missing")
            headers = tuple(_normalize_catalog_text(value) for value in header)
            if headers != CATALOG_COLUMN_NAMES:
                raise ValueError(f"{sheet.title}: product catalog headers do not match the supported layout")

            source_period = _catalog_period(period_row[0] if period_row else None, sheet.title)
            currency = "COP" if country_code == "CO" else "PEN"
            tax_code = "IVA_19" if country_code == "CO" else "IGV_18"
            basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
            for excel_row, values in enumerate(rows, start=CATALOG_HEADER_ROW + 1):
                values = tuple(values)
                if not any(value is not None for value in values):
                    continue
                padded = values + (None,) * (len(CATALOG_COLUMN_NAMES) - len(values))
                row_country = _normalize_catalog_text(padded[0])
                if row_country == "total" and padded[4] is None and padded[9] is None and padded[10] is None:
                    continue
                if len(values) > len(CATALOG_COLUMN_NAMES):
                    raise ValueError(f"{sheet.title} row {excel_row}: unexpected extra columns")
                if row_country != _normalize_catalog_text(sheet.title):
                    raise ValueError(f"{sheet.title} row {excel_row}: country does not match worksheet")

                code = _catalog_required_text(padded[2], "code", sheet.title, excel_row, 100)
                product_key = (country_code, code)
                if product_key in seen_codes:
                    raise ValueError(f"{sheet.title} row {excel_row}: duplicate product code {code}")
                seen_codes.add(product_key)
                name = _catalog_required_text(padded[3], "product name", sheet.title, excel_row, 300)
                brand = _catalog_optional_text(padded[4])
                if brand and _normalize_catalog_text(brand) in {"no especificada", "generico", "n a"}:
                    brand = None
                if brand and len(brand) > 200:
                    raise ValueError(f"{sheet.title} row {excel_row}: brand/reference exceeds 200 characters")
                unit = _catalog_required_text(padded[5], "unit", sheet.title, excel_row, 40)
                minimum = _catalog_price(padded[6], "minimum", sheet.title, excel_row)
                maximum = _catalog_price(padded[7], "maximum", sheet.title, excel_row)
                average = _catalog_price(padded[8], "average", sheet.title, excel_row)
                if minimum > average or average > maximum:
                    raise ValueError(f"{sheet.title} row {excel_row}: expected minimum <= average <= maximum")
                source_name = _catalog_required_text(padded[9], "price source", sheet.title, excel_row, 240)
                category = _catalog_required_text(padded[10], "category", sheet.title, excel_row, 120)
                row_number = len(output) + 1
                output.append((row_number, {
                    "country_code": country_code,
                    "currency": currency,
                    "material_code": code,
                    "name": name,
                    "brand_reference": brand,
                    "unit": unit,
                    "category": category,
                    "minimum": minimum,
                    "maximum": maximum,
                    "average": average,
                    "source_name": source_name,
                    "source_reference": f"{basename} | {sheet.title} | Excel row {excel_row}",
                    "source_type": "PUBLIC_INDEX",
                    "observed_on": source_period,
                    "valid_until": None,
                    "tax_treatment": "INCLUDED",
                    "tax_code": tax_code,
                    "notes": (
                        f"Mínimo={_decimal_text(minimum)} Máximo={_decimal_text(maximum)} "
                        f"Promedio={_decimal_text(average)}; periodo reportado={source_period:%Y-%m}; "
                        "el XLSX no especifica dia exacto, URL ni vigencia. "
                        f"Marca/referencia={brand or 'No especificada'}."
                    ),
                }))
                if len(output) > MAX_IMPORT_ROWS:
                    raise OverflowError(f"The workbook exceeds the {MAX_IMPORT_ROWS}-row limit")
    finally:
        workbook.close()

    if not output:
        raise ValueError("The workbook contains no product-price rows")
    return output


def _normalize_catalog_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in text if not unicodedata.combining(char)).strip().casefold()


def _catalog_required_text(value: Any, label: str, sheet: str, row: int, maximum: int) -> str:
    text = _catalog_optional_text(value)
    if not text:
        raise ValueError(f"{sheet} row {row}: {label} is required")
    if len(text) > maximum:
        raise ValueError(f"{sheet} row {row}: {label} exceeds {maximum} characters")
    return text


def _catalog_optional_text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _catalog_price(value: Any, label: str, sheet: str, row: int) -> Decimal:
    try:
        price = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{sheet} row {row}: {label} must be numeric") from exc
    if not price.is_finite() or price <= 0:
        raise ValueError(f"{sheet} row {row}: {label} must be a positive finite number")
    return price.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _catalog_period(value: Any, sheet: str) -> date:
    normalized = _normalize_catalog_text(value)
    match = re.search(r"actualizado:\s*([a-z]+)\s+(\d{4})", normalized)
    if not match or match.group(1) not in SPANISH_MONTHS:
        raise ValueError(f"{sheet}: update period must include 'Actualizado: <mes> <año>'")
    return date(int(match.group(2)), SPANISH_MONTHS[match.group(1)], 1)


def _read_csv(content: bytes) -> list[tuple[int, dict[str, Any]]]:
    try:
        text_content = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV must be encoded as UTF-8") from exc

    try:
        dialect = csv.Sniffer().sniff(text_content[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text_content), dialect=dialect)
    if not reader.fieldnames:
        raise ValueError("CSV header row is required")
    headers = [_normalize_header(name) for name in reader.fieldnames]
    if any(not name for name in headers) or len(headers) != len(set(headers)):
        raise ValueError("CSV headers must be non-empty and unique")

    output: list[tuple[int, dict[str, Any]]] = []
    for row_number, values in enumerate(reader, start=2):
        if None in values:
            raise ValueError(f"CSV row {row_number} has more cells than the header")
        mapped = {
            headers[index]: _normalize_cell(values.get(reader.fieldnames[index]))
            for index in range(len(headers))
        }
        if any(value is not None for value in mapped.values()):
            output.append((row_number, mapped))
            if len(output) > MAX_IMPORT_ROWS:
                raise OverflowError(f"The file exceeds the {MAX_IMPORT_ROWS}-row limit")
    return output


def _read_xlsx(content: bytes) -> list[tuple[int, dict[str, Any]]]:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (BadZipFile, InvalidFileException, OSError) as exc:
        raise ValueError("XLSX workbook is invalid or unreadable") from exc
    try:
        worksheet = workbook.active
        iterator = worksheet.iter_rows(values_only=True)
        header_row = next(iterator, None)
        if not header_row:
            raise ValueError("XLSX header row is required")
        headers = [_normalize_header(value) for value in header_row]
        if any(not name for name in headers) or len(headers) != len(set(headers)):
            raise ValueError("XLSX headers must be non-empty and unique")

        output: list[tuple[int, dict[str, Any]]] = []
        for row_number, values in enumerate(iterator, start=2):
            mapped = {
                headers[index]: _normalize_cell(values[index] if index < len(values) else None)
                for index in range(len(headers))
            }
            if any(value is not None for value in mapped.values()):
                output.append((row_number, mapped))
                if len(output) > MAX_IMPORT_ROWS:
                    raise OverflowError(f"The file exceeds the {MAX_IMPORT_ROWS}-row limit")
        return output
    finally:
        workbook.close()


def _normalize_header(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value
