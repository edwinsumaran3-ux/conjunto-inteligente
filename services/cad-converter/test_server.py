import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

import server
from conversion_review import sign_report
from server import _looks_like_dxf, _warning_count


class ConverterOutputTests(unittest.TestCase):
    def test_accepts_dxf_with_entities_and_eof(self):
        self.assertTrue(_looks_like_dxf(b"0\nSECTION\n2\nHEADER\n0\nSECTION\n2\nENTITIES\n0\nLINE\n0\nENDSEC\n0\nEOF\n"))

    def test_rejects_non_dxf_output(self):
        self.assertFalse(_looks_like_dxf(b"not a DXF"))

    def test_counts_converter_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            stderr = Path(directory) / "stderr.txt"
            stderr.write_bytes(b"Warning: entity skipped\nSUCCESS\nWarning: hatch skipped\n")
            self.assertEqual(_warning_count(stderr), 2)

    def test_approval_requires_individual_token_and_persists_signed_record(self):
        worker_token = "worker-secret"
        approver_token = "approver-secret"
        ifc_content = b"IFC4 test model"
        ifc_hash = hashlib.sha256(ifc_content).hexdigest()
        report = {
            "conversion_review": {
                "gate": {"state": "BORRADOR", "pending_findings": 1},
                "verifications": {"ifc_opens": "pass"},
                "ifc_sha256": ifc_hash,
                "header": {"converter_version": "2.7.1"},
                "findings": [{
                    "id": "WALL-THICKNESS-ASSUMED",
                    "severity": "MEDIA",
                    "final_status": "PENDIENTE",
                }],
            },
        }
        report["review_hmac"] = sign_report(report, worker_token)
        report_content = json.dumps(report).encode("utf-8")
        report_hash = hashlib.sha256(report_content).hexdigest()
        approval_request = {
            "ifc_sha256": ifc_hash,
            "report_sha256": report_hash,
            "report_version": "2.7.1",
            "decisions": [{
                "finding_id": "WALL-THICKNESS-ASSUMED",
                "decision": "ACCEPT_AS_IS",
                "justification": "Revisado y aceptado para el alcance aprobado.",
            }],
        }
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("model.ifc", ifc_content)
            bundle.writestr("report.json", report_content)
            bundle.writestr(
                "approval.json",
                json.dumps(approval_request).encode("utf-8"),
            )
        payload = archive.getvalue()

        with tempfile.TemporaryDirectory() as directory:
            approval_dir = Path(directory) / "approvals"
            httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                with (
                    patch.object(server, "TOKEN", worker_token),
                    patch.dict(os.environ, {
                        "CAD_APPROVER_TOKENS_JSON": json.dumps({
                            approver_token: "Aprobadora registrada",
                        }),
                        "CAD_APPROVAL_STORE": str(approval_dir),
                    }),
                    patch.object(
                        server.tempfile,
                        "gettempdir",
                        return_value=str(Path(directory).parent / "unrelated-temp-root"),
                    ),
                ):
                    url = f"http://127.0.0.1:{httpd.server_port}/approve"
                    headers = {
                        "Content-Type": "application/zip",
                        "X-Worker-Token": worker_token,
                    }
                    request = urllib.request.Request(url, data=payload, headers=headers)
                    with self.assertRaises(urllib.error.HTTPError) as unauthorized:
                        urllib.request.urlopen(request)
                    self.assertEqual(unauthorized.exception.code, 403)

                    headers["X-Approver-Token"] = approver_token
                    request = urllib.request.Request(url, data=payload, headers=headers)
                    with urllib.request.urlopen(request) as response:
                        result = json.loads(response.read())
                    self.assertEqual(response.status, 201)
                    self.assertEqual(result["who"], "Aprobadora registrada")
                    self.assertEqual(result["quality_gate"]["state"], "OFICIAL")
                    approval_path = approval_dir / f"{ifc_hash}.approval.json"
                    self.assertTrue(approval_path.exists())
                    persisted = json.loads(approval_path.read_text(encoding="utf-8"))
                    self.assertEqual(persisted["report_sha256"], report_hash)
                    self.assertEqual(
                        persisted["decisions"][0]["finding_id"],
                        "WALL-THICKNESS-ASSUMED",
                    )
            finally:
                httpd.shutdown()
                thread.join()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
