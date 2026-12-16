import unittest
from unittest.mock import patch

from backend.app.modules.digital_twin.api import dwg_conversion


class DwgConversionTests(unittest.TestCase):
    def test_conversion_flags_require_explicit_true(self):
        self.assertTrue(dwg_conversion._enabled("true"))
        self.assertTrue(dwg_conversion._enabled("YES"))
        self.assertFalse(dwg_conversion._enabled(None))
        self.assertFalse(dwg_conversion._enabled("false"))

    def test_download_filename_uses_safe_basename(self):
        self.assertEqual(dwg_conversion._download_filename(r"C:\plans\Tower plan!.dwg"), "Tower_plan.dxf")
        self.assertEqual(dwg_conversion._download_filename("../../muestra.dwg"), "muestra.dxf")

    def test_converter_proxy_sends_raw_dwgs_and_reads_warning_header(self):
        seen = {}

        class FakeResponse:
            status = 200
            headers = {"X-Conversion-Warnings": "3"}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, limit):
                seen["limit"] = limit
                return b"converted DXF"

        def fake_urlopen(request, timeout):
            seen["url"] = request.full_url
            seen["body"] = request.data
            seen["token"] = request.get_header("X-worker-token")
            seen["timeout"] = timeout
            return FakeResponse()

        with patch.object(dwg_conversion, "urlopen", fake_urlopen):
            result, warnings = dwg_conversion._post_to_converter(
                "http://cad-converter:8080/convert", "worker-secret", b"DWG bytes"
            )

        self.assertEqual(result, b"converted DXF")
        self.assertEqual(warnings, 3)
        self.assertEqual(
            seen,
            {
                "url": "http://cad-converter:8080/convert",
                "body": b"DWG bytes",
                "token": "worker-secret",
                "timeout": dwg_conversion.CONVERTER_TIMEOUT_SECONDS,
                "limit": dwg_conversion.MAX_DXF_BYTES + 1,
            },
        )
