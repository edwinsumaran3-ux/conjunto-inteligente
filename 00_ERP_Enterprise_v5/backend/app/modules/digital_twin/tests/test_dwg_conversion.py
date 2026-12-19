import asyncio
import os
import unittest
from unittest.mock import patch

from backend.app.modules.digital_twin.api import dwg_conversion


class DwgConversionTests(unittest.TestCase):
    def test_capabilities_report_unconfigured_converter_without_network_call(self):
        variables = {
            "DWG_CONVERTER_URL": "",
            "DWG_CONVERTER_TOKEN": "",
            "DWG_CONVERSION_ENABLED": "true",
            "DWG_CONVERSION_GPL_REVIEWED": "true",
            "CAD_AGENT_URL": "",
            "CAD_AGENT_TOKEN": "",
        }
        with patch.dict(os.environ, variables), patch.object(dwg_conversion, "_converter_is_healthy") as healthcheck:
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertEqual(
            result,
            {
                "converter_available": False,
                "dxf_to_ifc_enabled": False,
                "dwg_to_dxf_enabled": False,
                "cad_agent_configured": False,
                "reason": "not_configured",
            },
        )
        healthcheck.assert_not_called()

    def test_capabilities_report_configured_cad_agent_without_exposing_credentials(self):
        variables = {
            "DWG_CONVERTER_URL": "",
            "DWG_CONVERTER_TOKEN": "",
            "CAD_AGENT_URL": "http://cad-agent:8000",
            "CAD_AGENT_TOKEN": "test-token",
        }
        with patch.dict(os.environ, variables):
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertTrue(result["cad_agent_configured"])
        self.assertNotIn("CAD_AGENT_TOKEN", result)

    def test_capabilities_require_worker_health_and_explicit_dwg_approval(self):
        variables = {
            "DWG_CONVERTER_URL": "http://cad-converter:8080",
            "DWG_CONVERTER_TOKEN": "test-token",
            "DWG_CONVERSION_ENABLED": "true",
            "DWG_CONVERSION_GPL_REVIEWED": "false",
        }
        with patch.dict(os.environ, variables), patch.object(
            dwg_conversion, "_converter_is_healthy", return_value=True
        ):
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertTrue(result["converter_available"])
        self.assertTrue(result["dxf_to_ifc_enabled"])
        self.assertFalse(result["dwg_to_dxf_enabled"])
        self.assertEqual(result["reason"], "gpl_review_required")

    def test_capabilities_disable_all_conversion_when_worker_is_unreachable(self):
        variables = {
            "DWG_CONVERTER_URL": "http://cad-converter:8080",
            "DWG_CONVERTER_TOKEN": "test-token",
            "DWG_CONVERSION_ENABLED": "true",
            "DWG_CONVERSION_GPL_REVIEWED": "true",
            "CAD_AGENT_URL": "",
            "CAD_AGENT_TOKEN": "",
        }
        with patch.dict(os.environ, variables), patch.object(
            dwg_conversion, "_converter_is_healthy", return_value=False
        ):
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertEqual(result["reason"], "unavailable")
        self.assertFalse(result["dxf_to_ifc_enabled"])
        self.assertFalse(result["dwg_to_dxf_enabled"])

    def test_capabilities_enable_dwg_only_after_all_gates_pass(self):
        variables = {
            "DWG_CONVERTER_URL": "http://cad-converter:8080",
            "DWG_CONVERTER_TOKEN": "test-token",
            "DWG_CONVERSION_ENABLED": "true",
            "DWG_CONVERSION_GPL_REVIEWED": "true",
            "CAD_AGENT_URL": "",
            "CAD_AGENT_TOKEN": "",
        }
        with patch.dict(os.environ, variables), patch.object(
            dwg_conversion, "_converter_is_healthy", return_value=True
        ):
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertTrue(result["dxf_to_ifc_enabled"])
        self.assertTrue(result["dwg_to_dxf_enabled"])
        self.assertFalse(result["cad_agent_configured"])
        self.assertIsNone(result["reason"])

    def test_capabilities_keep_dwg_disabled_without_explicit_enable_flag(self):
        variables = {
            "DWG_CONVERTER_URL": "http://cad-converter:8080",
            "DWG_CONVERTER_TOKEN": "test-token",
            "DWG_CONVERSION_ENABLED": "false",
            "DWG_CONVERSION_GPL_REVIEWED": "true",
            "CAD_AGENT_URL": "",
            "CAD_AGENT_TOKEN": "",
        }
        with patch.dict(os.environ, variables), patch.object(
            dwg_conversion, "_converter_is_healthy", return_value=True
        ):
            result = asyncio.run(dwg_conversion.conversion_capabilities())

        self.assertTrue(result["dxf_to_ifc_enabled"])
        self.assertFalse(result["dwg_to_dxf_enabled"])
        self.assertEqual(result["reason"], "dwg_disabled")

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
