import unittest
from unittest.mock import patch

import pypdfium2
import pytesseract
from pdf_plan_reader import extract_area_schedule, read_plan_pdf


class PdfPlanReaderTests(unittest.TestCase):
    def test_extracts_consistent_area_schedule_from_text(self):
        result = extract_area_schedule([{
            "page": 1,
            "method": "TEXT",
            "text": (
                "Comprobado y coincide: 60.50 + 49.50 + 49.50 = 159.50 m2; "
                "lote 7.00 x 12.50 = 87.50 m2; "
                "area libre 87.50 - 60.50 = 27.00 m2."
            ),
        }])

        self.assertEqual(result["status"], "EXTRACTED_REQUIRES_REVIEW")
        self.assertTrue(result["arithmetic_valid"])
        self.assertEqual(
            [result["floor_1"], result["floor_2"], result["floor_3"], result["total"]],
            [60.5, 49.5, 49.5, 159.5],
        )
        self.assertEqual(result["lot_dimensions_m"], [7.0, 12.5])
        self.assertEqual(result["open_area_m2"], 27.0)
        self.assertTrue(result["requires_human_review"])

    def test_marks_inconsistent_area_arithmetic_for_review(self):
        result = extract_area_schedule([{
            "page": 1,
            "method": "OCR",
            "text": (
                "Comprobado y coincide: 60.50 + 49.50 + 49.50 = 150.00 m2; "
                "lote 7.00 x 12.50 = 87.50 m2; "
                "area libre 87.50 - 60.50 = 27.00 m2."
            ),
        }])

        self.assertEqual(result["status"], "ARITHMETIC_CONFLICT_REQUIRES_REVIEW")
        self.assertFalse(result["arithmetic_valid"])

    def test_rejects_non_pdf_reference(self):
        with self.assertRaisesRegex(ValueError, "firma PDF"):
            read_plan_pdf(b"not a pdf")

    def test_ocr_is_reported_separately_from_embedded_text(self):
        area_text = (
            "Comprobado y coincide: 60.50 + 49.50 + 49.50 = 159.50 m2; "
            "lote 7.00 x 12.50 = 87.50 m2; "
            "area libre 87.50 - 60.50 = 27.00 m2."
        )

        class FakeTextPage:
            def __init__(self, text):
                self.text = text

            def get_text_range(self, **_kwargs):
                return self.text

            def close(self):
                pass

        class FakeBitmap:
            def to_pil(self):
                return object()

        class FakePage:
            def __init__(self, text):
                self.text = text

            def get_textpage(self):
                return FakeTextPage(self.text)

            def render(self, **_kwargs):
                return FakeBitmap()

        class FakeDocument:
            def __init__(self, _content):
                self.pages = [FakePage(area_text), FakePage("ARQ 1/3 - Planta primer piso")]

            def __len__(self):
                return len(self.pages)

            def __getitem__(self, index):
                return self.pages[index]

            def close(self):
                pass

        ocr_data = {
            "text": ["patio", "NP+2.95"],
            "conf": ["91", "85"],
        }
        with (
            patch.object(pypdfium2, "PdfDocument", FakeDocument),
            patch.object(
                pytesseract,
                "image_to_data",
                return_value=ocr_data,
            ),
        ):
            result = read_plan_pdf(b"%PDF-test")

        self.assertEqual(result["ocr_status"], "USED")
        self.assertEqual(result["ocr_pages"], 1)
        self.assertEqual(result["ocr_mean_confidence"], 88.0)
        self.assertEqual(result["area_schedule"]["source_method"], "TEXT")
        self.assertEqual(result["page_extracts"][1]["ocr_confidence"], 88.0)

    def test_incomplete_open_area_arithmetic_is_reported_without_crashing(self):
        result = extract_area_schedule([{
            "page": 1,
            "method": "OCR",
            "text": (
                "Comprobado y coincide: 60.50 + 49.50 + 49.50 = 159.50 m2; "
                "area libre 87.50 - 60.50 = 27.00 m2."
            ),
        }])

        self.assertEqual(result["status"], "ARITHMETIC_CONFLICT_REQUIRES_REVIEW")
        self.assertFalse(result["arithmetic_valid"])

    def test_reports_page_timeout_and_continues_reading_text_pages(self):
        area_text = (
            "Comprobado y coincide: 60.50 + 49.50 + 49.50 = 159.50 m2; "
            "lote 7.00 x 12.50 = 87.50 m2; "
            "area libre 87.50 - 60.50 = 27.00 m2."
        )

        class FakeTextPage:
            def __init__(self, text):
                self.text = text

            def get_text_range(self, **_kwargs):
                return self.text

            def close(self):
                pass

        class FakeBitmap:
            def to_pil(self):
                return object()

        class FakePage:
            def __init__(self, text):
                self.text = text

            def get_textpage(self):
                return FakeTextPage(self.text)

            def render(self, **_kwargs):
                return FakeBitmap()

        class FakeDocument:
            def __init__(self, _content):
                self.pages = [FakePage("plano escaneado"), FakePage(area_text)]

            def __len__(self):
                return len(self.pages)

            def __getitem__(self, index):
                return self.pages[index]

            def close(self):
                pass

        with (
            patch.object(pypdfium2, "PdfDocument", FakeDocument),
            patch.object(
                pytesseract,
                "image_to_data",
                side_effect=RuntimeError("Tesseract process timeout"),
            ),
        ):
            result = read_plan_pdf(b"%PDF-test")

        self.assertEqual(result["ocr_status"], "INCOMPLETE")
        self.assertIn("OCR_TIMEOUT_PAGE_1", result["warnings"])
        self.assertEqual(result["page_extracts"][0]["method"], "OCR_TIMEOUT")
        self.assertEqual(result["area_schedule"]["source_page"], 2)


if __name__ == "__main__":
    unittest.main()
