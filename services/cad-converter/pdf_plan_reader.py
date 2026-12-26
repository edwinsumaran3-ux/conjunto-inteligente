from __future__ import annotations

import hashlib
import re
import time
import unicodedata

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 60
MAX_OCR_PAGES = 20
MAX_OCR_SECONDS = 30
OCR_PAGE_TIMEOUT_SECONDS = 8
OCR_DPI = 120

_NUMBER = r"(?P<{name}>\d{{1,3}}[.,]\d{{1,2}})"
_AREA_SCHEDULE = re.compile(
    r"comprobado\s+y\s+coincide\s*:?\s*"
    + _NUMBER.format(name="floor_1")
    + r"\s*\+\s*"
    + _NUMBER.format(name="floor_2")
    + r"\s*\+\s*"
    + _NUMBER.format(name="floor_3")
    + r"\s*=\s*"
    + _NUMBER.format(name="total")
    + r"\s*m\s*2"
)
_LOT = re.compile(
    r"lote\s*"
    + _NUMBER.format(name="width")
    + r"\s*[x*]\s*"
    + _NUMBER.format(name="depth")
    + r"\s*=\s*"
    + _NUMBER.format(name="area")
    + r"\s*m\s*2"
)
_OPEN_AREA = re.compile(
    r"area\s+libre\s*"
    + _NUMBER.format(name="lot_area")
    + r"\s*-\s*"
    + _NUMBER.format(name="floor_1")
    + r"\s*=\s*"
    + _NUMBER.format(name="area")
    + r"\s*m\s*2"
)


def _normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain.lower().replace("²", "2")).strip()


def _number(value: str) -> float:
    return float(value.replace(",", "."))


def extract_area_schedule(pages: list[dict]) -> dict:
    for page in pages:
        text = _normalize_text(page.get("text", ""))
        schedule_match = _AREA_SCHEDULE.search(text)
        if not schedule_match:
            continue
        area_values = {
            key: _number(value)
            for key, value in schedule_match.groupdict().items()
        }
        lot_match = _LOT.search(text)
        open_match = _OPEN_AREA.search(text)
        if lot_match:
            area_values["lot_dimensions_m"] = [
                _number(lot_match.group("width")),
                _number(lot_match.group("depth")),
            ]
            area_values["lot_area_m2"] = _number(lot_match.group("area"))
        if open_match:
            area_values["open_area_m2"] = _number(open_match.group("area"))
        arithmetic_ok = (
            abs(sum(area_values[f"floor_{index}"] for index in range(1, 4))
                - area_values["total"]) <= 0.02
        )
        if lot_match:
            arithmetic_ok = arithmetic_ok and abs(
                area_values["lot_dimensions_m"][0]
                * area_values["lot_dimensions_m"][1]
                - area_values["lot_area_m2"]
            ) <= 0.02
        if open_match:
            arithmetic_ok = arithmetic_ok and (
                "lot_area_m2" in area_values
                and abs(
                    area_values["lot_area_m2"] - area_values["floor_1"]
                    - area_values["open_area_m2"]
                ) <= 0.02
            )
        return {
            "status": (
                "EXTRACTED_REQUIRES_REVIEW"
                if arithmetic_ok
                else "ARITHMETIC_CONFLICT_REQUIRES_REVIEW"
            ),
            "source_page": page["page"],
            "source_method": page["method"],
            "arithmetic_valid": arithmetic_ok,
            "requires_human_review": True,
            **area_values,
        }
    return {
        "status": "NOT_FOUND_REQUIRES_REVIEW",
        "source_page": None,
        "source_method": None,
        "arithmetic_valid": False,
        "requires_human_review": True,
    }


def read_plan_pdf(content: bytes, filename: str = "reference.pdf") -> dict:
    if not content:
        raise ValueError("El PDF de referencia está vacío.")
    if len(content) > MAX_PDF_BYTES:
        raise ValueError("El PDF de referencia supera el límite de 50 MiB.")
    if not content.startswith(b"%PDF-"):
        raise ValueError("El archivo de referencia no tiene una firma PDF válida.")

    import pypdfium2 as pdfium
    import pytesseract

    try:
        document = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as exc:
        raise ValueError("No fue posible abrir el PDF de referencia.") from exc
    try:
        page_count = len(document)
        if page_count == 0 or page_count > MAX_PDF_PAGES:
            raise ValueError(
                f"El PDF debe tener entre 1 y {MAX_PDF_PAGES} páginas."
            )

        extracted_pages = []
        ocr_pages = 0
        ocr_confidences = []
        warnings = []
        ocr_unavailable = False
        ocr_time_limit_reached = False
        ocr_deadline = time.monotonic() + MAX_OCR_SECONDS
        for index in range(page_count):
            page = document[index]
            text_page = page.get_textpage()
            text = text_page.get_text_range(
                index=0, count=-1, force_this=True,
            ) or ""
            text_page.close()
            method = "TEXT"

            normalized_text = _normalize_text(text)
            page_confidence = None
            should_ocr = (
                len(normalized_text) < 100
                and "toma de apoyo" not in normalized_text
                and ocr_pages < MAX_OCR_PAGES
            )
            if should_ocr and not ocr_unavailable:
                if ocr_time_limit_reached or time.monotonic() >= ocr_deadline:
                    warnings.append("OCR_TIME_BUDGET_EXCEEDED")
                    ocr_time_limit_reached = True
                    method = "OCR_SKIPPED_TIME_LIMIT"
                else:
                    try:
                        image = page.render(scale=OCR_DPI / 72).to_pil()
                        remaining_seconds = max(
                            0.1,
                            ocr_deadline - time.monotonic(),
                        )
                        result = pytesseract.image_to_data(
                            image,
                            lang="spa+eng",
                            config="--psm 11",
                            output_type=pytesseract.Output.DICT,
                            timeout=min(
                                OCR_PAGE_TIMEOUT_SECONDS,
                                remaining_seconds,
                            ),
                        )
                    except pytesseract.TesseractNotFoundError:
                        warnings.append("TESSERACT_NOT_INSTALLED_OCR_INCOMPLETE")
                        ocr_unavailable = True
                    except pytesseract.TesseractError as exc:
                        warnings.append(
                            f"OCR_FAILED_PAGE_{index + 1}:{str(exc)[:160]}"
                        )
                    except RuntimeError as exc:
                        if str(exc) != "Tesseract process timeout":
                            raise
                        warnings.append(f"OCR_TIMEOUT_PAGE_{index + 1}")
                        method = "OCR_TIMEOUT"
                    else:
                        words = [
                            word.strip()
                            for word in result.get("text", [])
                            if word and word.strip()
                        ]
                        text = " ".join(words)
                        confidences = []
                        for confidence in result.get("conf", []):
                            try:
                                numeric_confidence = float(confidence)
                            except (TypeError, ValueError):
                                continue
                            if numeric_confidence >= 0:
                                confidences.append(numeric_confidence)
                        if confidences:
                            ocr_confidences.append(sum(confidences) / len(confidences))
                            page_confidence = round(
                                sum(confidences) / len(confidences), 1,
                            )
                        method = "OCR"
                        ocr_pages += 1

            if should_ocr and ocr_unavailable:
                method = "OCR_UNAVAILABLE"
            extracted_pages.append({
                "page": index + 1,
                "method": method,
                "ocr_confidence": page_confidence,
                "text": text,
            })

        if any(
            len(_normalize_text(page["text"])) < 100
            and page["method"] in {
                "TEXT",
                "OCR_UNAVAILABLE",
                "OCR_TIMEOUT",
                "OCR_SKIPPED_TIME_LIMIT",
            }
            and "toma de apoyo" not in _normalize_text(page["text"])
            for page in extracted_pages
        ):
            warnings.append("SCANNED_PAGES_REQUIRE_MANUAL_REVIEW")

        area_schedule = extract_area_schedule(extracted_pages)
        source_methods = sorted({page["method"] for page in extracted_pages})
        ocr_incomplete = any(
            warning == "OCR_TIME_BUDGET_EXCEEDED"
            or warning.startswith(("OCR_TIMEOUT_PAGE_", "OCR_FAILED_PAGE_"))
            for warning in warnings
        )
        return {
            "filename": filename,
            "sha256": hashlib.sha256(content).hexdigest(),
            "page_count": page_count,
            "text_pages": sum(page["method"] == "TEXT" for page in extracted_pages),
            "ocr_pages": ocr_pages,
            "ocr_status": (
                "UNAVAILABLE" if ocr_unavailable
                else "PARTIAL" if ocr_incomplete and ocr_pages
                else "INCOMPLETE" if ocr_incomplete
                else "USED" if ocr_pages
                else "NOT_NEEDED"
            ),
            "ocr_mean_confidence": (
                round(sum(ocr_confidences) / len(ocr_confidences), 1)
                if ocr_confidences else None
            ),
            "source_methods": source_methods,
            "area_schedule": area_schedule,
            "page_extracts": [
                {
                    "page": page["page"],
                    "method": page["method"],
                    "ocr_confidence": page["ocr_confidence"],
                    "text": page["text"][:2000],
                    "truncated": len(page["text"]) > 2000,
                }
                for page in extracted_pages
            ],
            "warnings": sorted(set(warnings)),
            "requires_human_review": True,
        }
    finally:
        document.close()
