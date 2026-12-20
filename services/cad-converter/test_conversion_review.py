import hashlib
import tempfile
import unittest
from pathlib import Path

from conversion_review import (
    add_finding,
    build_report,
    evaluate_gate,
    new_review,
)


class ConversionReviewTests(unittest.TestCase):
    def test_finding_requires_all_fields_and_gate_stays_draft(self):
        review = new_review(b"DXF", "plan.dxf")
        add_finding(
            review,
            "TEST-001",
            "test",
            "MEDIA",
            {"entity": "line", "layer": "A-MUROS", "handle": "1A"},
            "Dato pendiente",
            {"value": 1},
            "ASUMIDO_REQUIERE_CONFIRMACION",
            None,
            1,
            "PENDIENTE",
        )
        review["verifications"] = {"ifc_opens": "pass"}
        gate = evaluate_gate(review)
        self.assertEqual(gate["state"], "BORRADOR")
        self.assertTrue(gate["requires_professional_review"])
        self.assertFalse(gate["control_ready"])
        self.assertEqual(build_report(review)["openings"]["detected"], 0)

    def test_ready_for_review_requires_no_pending_findings(self):
        review = new_review(b"DXF", "plan.dxf")
        review["verifications"] = {"ifc_opens": "pass", "unique_global_ids": "pass"}
        gate = evaluate_gate(review)
        self.assertEqual(gate["state"], "LISTO_PARA_REVISION")

    def test_human_approval_is_in_the_review_structure(self):
        review = new_review(b"DXF", "plan.dxf")
        review["approval"] = {
            "who": "Persona responsable",
            "hash_at_approval": "abc",
        }
        gate = evaluate_gate(review)
        self.assertEqual(gate["state"], "BORRADOR")

    def test_build_report_is_machine_readable(self):
        review = new_review(b"DXF", "plan.dxf")
        report = build_report(review)
        self.assertEqual(report["header"]["sha256"], hashlib.sha256(b"DXF").hexdigest())
        self.assertIn("gate", report)
        self.assertIn("findings", report)


if __name__ == "__main__":
    unittest.main()
