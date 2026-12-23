import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import ifcopenshell
import ifcopenshell.util.element
from conversion_review import (
    add_finding,
    build_report,
    build_markdown_report,
    create_human_approval,
    evaluate_gate,
    new_review,
    review_ifc_file,
    review_generated_sensors,
    review_interfloor_beams,
    review_levels,
    review_openings,
    review_scale,
    review_walls,
    sign_report,
    verify_report_signature,
)
from dxf_preflight import analyze_dxf_document
from dxf_to_bim_pro import (
    MeshRec,
    Storey,
    build_ifc,
    embed_conversion_review,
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

    def test_interfloor_beam_candidates_are_reported_pending_without_geometry(self):
        review = new_review(b"DXF", "plan.dxf")
        candidates = [{
            "candidate_id": "Planta Baja-Planta Alta-01",
            "start_xy_m": [0.0, 0.0],
            "end_xy_m": [3.0, 0.0],
            "centerline_length_m": 3.0,
            "target_beam_top_elevation_m": 3.35,
            "section_base_m": None,
            "section_height_m": None,
        }]

        review_interfloor_beams({
            "inferred_interfloor_beams": {
                "status": "CANDIDATES_ONLY_NOT_CREATED",
                "generated": 0,
                "candidate_spans": candidates,
                "required_inputs": [
                    "Structural plan confirming each beam span",
                    "Confirmed beam section base and height",
                ],
            },
        }, review)

        report = build_report(review)
        markdown = build_markdown_report(review)
        self.assertEqual(report["interfloor_beams"]["candidate_spans"], candidates)
        self.assertEqual(report["gate"]["state"], "BORRADOR")
        self.assertEqual(report["gate"]["pending_findings"], 1)
        self.assertIn("Vigas entre niveles", markdown)
        self.assertIn("sección base × altura sin confirmar", markdown)

    def test_pending_findings_cannot_be_accepted_to_make_ifc_official(self):
        review = new_review(b"DXF", "plan.dxf")
        add_finding(
            review,
            "ASSUMPTION-001",
            "assumption",
            "ALTA",
            {"entity": "beam", "layer": None, "handle": None},
            "Sección sin confirmar.",
            {"section": None},
            "ASUMIDO_REQUIERE_CONFIRMACION",
            None,
            None,
            "PENDIENTE",
        )
        review["ifc_sha256"] = "ifc-hash"
        review["approval"] = {
            "ifc_sha256": "ifc-hash",
            "report_version": review["source"]["converter_version"],
            "decisions": [{
                "finding_id": "ASSUMPTION-001",
                "decision": "ACCEPT_AS_IS",
            }],
        }
        review["verifications"] = {
            "ifc_opens": "pass",
            "unique_global_ids": "pass",
        }

        gate = evaluate_gate(review)

        self.assertEqual(gate["state"], "BORRADOR")
        self.assertEqual(gate["pending_findings"], 1)
        self.assertFalse(gate["control_ready"])

    def test_generated_elements_cannot_become_official(self):
        review = new_review(b"DXF", "plan.dxf")
        review["generated_element_count"] = 1
        review["ifc_sha256"] = "ifc-hash"
        review["approval"] = {
            "ifc_sha256": "ifc-hash",
            "report_version": review["source"]["converter_version"],
        }
        review["verifications"] = {
            "ifc_opens": "pass",
            "unique_global_ids": "pass",
        }

        self.assertEqual(evaluate_gate(review)["state"], "BORRADOR")

    def test_human_approval_is_in_the_review_structure(self):
        review = new_review(b"DXF", "plan.dxf")
        review["approval"] = {
            "who": "Persona responsable",
            "hash_at_approval": "abc",
        }
        gate = evaluate_gate(review)
        self.assertEqual(gate["state"], "BORRADOR")

    def test_approval_is_bound_to_ifc_and_report_hash(self):
        ifc_content = b"IFC4 approved bytes"
        report_hash = hashlib.sha256(b"signed report").hexdigest()
        review = new_review(b"DXF", "plan.dxf")
        review["ifc_sha256"] = hashlib.sha256(ifc_content).hexdigest()
        review["verifications"] = {"ifc_opens": "pass"}

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "approval.json"
            approval = create_human_approval(
                str(path),
                "Aprobadora registrada",
                review["source"]["converter_version"],
                ifc_content,
                report_hash,
            )
            review["approval"] = approval
            self.assertEqual(evaluate_gate(review)["state"], "OFICIAL")
            self.assertTrue(path.exists())

        review["ifc_sha256"] = hashlib.sha256(b"modified IFC").hexdigest()
        self.assertEqual(evaluate_gate(review)["state"], "LISTO_PARA_REVISION")
        self.assertIsNone(review["approval"])

    def test_report_signature_detects_mutation(self):
        report = {"conversion_review": {"gate": {"state": "LISTO_PARA_REVISION"}}}
        report["review_hmac"] = sign_report(report, "test-key")

        self.assertTrue(verify_report_signature(report, "test-key"))
        report["conversion_review"]["gate"]["state"] = "OFICIAL"
        self.assertFalse(verify_report_signature(report, "test-key"))

    def test_build_report_is_machine_readable(self):
        review = new_review(b"DXF", "plan.dxf")
        report = build_report(review)
        self.assertEqual(report["header"]["sha256"], hashlib.sha256(b"DXF").hexdigest())
        self.assertIn("gate", report)
        self.assertIn("findings", report)

    def test_scale_mismatch_continues_with_evidence_and_pending_finding(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        for offset in (1, 2, 3):
            modelspace.add_linear_dim(
                base=(0, offset),
                p1=(0, 0),
                p2=(2.6, 0),
                dxfattribs={"layer": "A-COTAS"},
            ).render()
        preflight = analyze_dxf_document(document, "plan.dxf", b"fixture")
        review = new_review(b"fixture", "plan.dxf")

        decision = review_scale(
            document, review, preflight, "header", "automatic",
        )

        self.assertEqual(decision["unit_override"], "m")
        self.assertAlmostEqual(decision["factor"], 1.0)
        self.assertEqual(review["findings"][0]["final_status"], "PENDIENTE")
        self.assertEqual(
            review["findings"][0]["action"],
            "ASUMIDO_REQUIERE_CONFIRMACION",
        )
        self.assertEqual(review["findings"][0]["severity"], "ALTA")

    def test_scale_without_evidence_uses_declared_factor_and_marks_blocking_pending(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.FT
        preflight = analyze_dxf_document(document, "plan.dxf", b"fixture")
        review = new_review(b"fixture", "plan.dxf")

        decision = review_scale(
            document, review, preflight, "automatic", "automatic",
        )

        self.assertEqual(decision["factor"], 0.3048)
        self.assertEqual(review["findings"][0]["severity"], "BLOQUEANTE")
        self.assertEqual(review["findings"][0]["final_status"], "PENDIENTE")

    def test_invalid_unit_header_does_not_abort_scale_review(self):
        review = new_review(b"fixture", "plan.dxf")

        decision = review_scale(
            SimpleNamespace(header={"$INSUNITS": "invalid"}),
            review,
            {},
            "header",
            "automatic",
        )

        self.assertEqual(decision["factor"], 1.0)
        self.assertEqual(review["findings"][0]["severity"], "BLOQUEANTE")

    def test_opening_ledger_accounts_for_cut_pending_and_excluded(self):
        review = new_review(b"DXF", "plan.dxf")
        recs = [
            SimpleNamespace(ifc_class="IfcDoor"),
            SimpleNamespace(ifc_class="IfcWindow"),
        ]
        stats = {
            "wall_openings_detected_count": 3,
            "wall_openings_cut_count": 2,
            "wall_openings_cut_handles": ["1", "2"],
            "wall_openings_review_required": [
                {"handle": "2", "reason": "ASSUMED_WALL_WITHIN_0_60M"},
            ],
            "wall_openings_unapplied": [
                {"handle": "3", "reason": "NO_COMPATIBLE_WALL"},
            ],
        }

        summary = review_openings(recs, stats, review)

        self.assertEqual(summary, {
            "detected": 3,
            "cut": 1,
            "pending": 2,
            "details_truncated": False,
        })
        self.assertNotIn("OPENING-CLOSE-001", {finding["id"] for finding in review["findings"]})

    def test_openings_excluded_before_wall_association_remain_pending(self):
        review = new_review(b"DXF", "plan.dxf")
        stats = {
            "wall_openings_detected_count": 2,
            "wall_openings_cut_count": 1,
            "wall_openings_cut_handles": ["door-1"],
            "unattached_windows_excluded_records": [
                {
                    "handle": "window-1",
                    "name": "Ventana",
                    "reason": "WINDOW_NOT_ATTACHED_TO_WALL",
                },
            ],
        }

        summary = review_openings(
            [SimpleNamespace(ifc_class="IfcDoor")],
            stats,
            review,
        )

        self.assertEqual(summary, {
            "detected": 2,
            "cut": 1,
            "pending": 1,
            "details_truncated": False,
        })
        self.assertIn(
            "OPENING-EXCLUDED-window-1",
            {finding["id"] for finding in review["findings"]},
        )
        self.assertNotIn(
            "OPENING-CLOSE-001",
            {finding["id"] for finding in review["findings"]},
        )

    def test_opening_details_are_capped_without_losing_pending_totals(self):
        review = new_review(b"DXF", "plan.dxf")
        unapplied = [
            {"handle": f"WINDOW-{index}", "reason": "NO_COMPATIBLE_WALL"}
            for index in range(501)
        ]

        summary = review_openings(
            [],
            {
                "wall_openings_detected_count": 501,
                "wall_openings_unapplied_count": 501,
                "wall_openings_unapplied": unapplied,
            },
            review,
        )

        self.assertEqual(summary["pending"], 501)
        self.assertTrue(summary["details_truncated"])
        self.assertEqual(
            sum(finding["rule"] == "opening association" for finding in review["findings"]),
            500,
        )
        truncation = next(
            finding for finding in review["findings"]
            if finding["id"] == "OPENING-DETAILS-TRUNCATED"
        )
        self.assertEqual(truncation["evidence"]["pending_details_omitted"], 1)

    def test_corrected_opening_associations_are_logged_as_resolved(self):
        review = new_review(b"DXF", "plan.dxf")

        review_openings(
            [SimpleNamespace(ifc_class="IfcDoor")],
            {
                "wall_openings_detected_count": 1,
                "wall_openings_cut_count": 1,
                "wall_openings_cut_handles": ["DOOR-1"],
                "wall_openings_corrected_count": 1,
                "wall_openings_corrected": [{
                    "handle": "DOOR-1",
                    "name": "Door",
                    "wall_handle": "WALL-1",
                    "distance_m": 0.2,
                    "opening_storey": "Planta Alta",
                    "wall_storey": "Planta Baja",
                }],
            },
            review,
        )

        correction = next(
            finding for finding in review["findings"]
            if finding["id"] == "OPENING-CORRECTED-DOOR-1"
        )
        self.assertEqual(correction["action"], "CORREGIDO_AUTOMATICO")
        self.assertEqual(correction["final_status"], "RESUELTO")
        self.assertEqual(correction["evidence"]["distance_m"], 0.2)

    def test_generated_sensor_placeholders_are_reported_and_keep_draft_gate(self):
        review = new_review(b"DXF", "plan.dxf")

        review_generated_sensors(
            [{"name": "Sensor temperatura 1", "storey": "Planta Baja"}],
            review,
        )

        report = build_report(review)
        self.assertEqual(report["generated_sensor_count"], 1)
        self.assertEqual(report["generated_element_count"], 1)
        self.assertEqual(report["gate"]["state"], "BORRADOR")
        sensor_finding = next(
            finding for finding in report["findings"]
            if finding["id"] == "GENERATED-SENSORS"
        )
        self.assertEqual(sensor_finding["evidence"]["origin"], "GENERATED")

    def test_generated_sensor_counts_match_ifc_and_cannot_clear_official_gate(self):
        storeys = [
            Storey(
                "Planta Baja", 0.0, 3.0, "DXF_LEVEL_ELEVATION",
                "DXF_LEVEL_ELEVATION",
            ),
        ]
        space = MeshRec(
            name="Room",
            category="Espacios",
            ifc_class="IfcSpace",
            storey="Planta Baja",
            elev=0.0,
            color=(1.0, 1.0, 1.0, 0.0),
            verts=[
                (0.0, 0.0, 0.0), (4.0, 0.0, 0.0),
                (4.0, 4.0, 0.0), (0.0, 4.0, 0.0),
                (0.0, 0.0, 3.0), (4.0, 0.0, 3.0),
                (4.0, 4.0, 3.0), (0.0, 4.0, 3.0),
            ],
            tris=[
                (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
                (0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7),
            ],
            psets={"BIMPro_Source": {"Origin": "DXF"}},
            handle="SPACE-1",
            is_space=True,
            center=(2.0, 2.0, 1.5),
        )
        review = new_review(b"DXF", "plan.dxf")
        review["summary"] = {"entities_read": 1, "elements_created": 1}

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "sensors.ifc"
            ifc_info = build_ifc(
                [space], storeys, "Test", "Tester", "Test", str(output),
                twin=True,
            )
            review_generated_sensors(ifc_info["sensors"], review)
            checks = review_ifc_file(str(output), review, [space], storeys)

        self.assertEqual(checks["ifc_class_counts"], "pass")
        self.assertEqual(review["ifc_class_counts"]["expected"]["IfcSensor"], 3)
        self.assertEqual(review["ifc_class_counts"]["actual"]["IfcSensor"], 3)
        self.assertEqual(
            checks["no_generated_elements_for_official"],
            "not-run",
        )
        self.assertEqual(evaluate_gate(review)["state"], "BORRADOR")

    def test_markdown_report_includes_ifc_measurements(self):
        review = new_review(b"DXF", "plan.dxf")
        review["ifc_height"] = {
            "expected_max_m": 5.4,
            "actual_max_m": 5.4,
            "tolerance_m": 0.05,
            "expected_source": "MULTI_LEVEL_ELEVATION_EVIDENCE",
        }
        review["ifc_class_counts"] = {
            "expected": {"IfcWall": 2},
            "actual": {"IfcWall": 2},
        }

        markdown = build_markdown_report(review)

        self.assertIn("## Altura IFC", markdown)
        self.assertIn("## Conteo por clase IFC", markdown)
        self.assertIn("IfcWall: esperado 2, IFC 2", markdown)

    def test_inferred_storey_height_keeps_level_gate_pending(self):
        review = new_review(b"DXF", "plan.dxf")

        review_levels(
            [
                Storey(
                    "Planta Baja", 0.0, 2.7, "DXF_LEVEL_ELEVATION",
                    "DXF_LEVEL_ELEVATION",
                ),
                Storey(
                    "Planta Alta", 2.7, 5.4, "TEXT_LABEL_HEIGHT_ASSUMPTION",
                    "TEXT_LABEL_HEIGHT_ASSUMPTION",
                ),
            ],
            review,
        )

        self.assertTrue(any(
            finding["id"] == "LEVEL-002"
            and finding["final_status"] == "PENDIENTE"
            for finding in review["findings"]
        ))

    def test_zero_z_layer_levels_report_missing_real_elevations(self):
        review = new_review(b"DXF", "plan.dxf")

        review_levels(
            [
                Storey(
                    "Planta Baja", 0.0, 3.2,
                    "LAYER_NUMBER_2D_ASSUMPTION", "LEVEL_HEIGHT_ASSUMPTION",
                ),
                Storey(
                    "Planta Alta", 3.2, 6.4,
                    "LAYER_NUMBER_2D_ASSUMPTION", "LEVEL_HEIGHT_ASSUMPTION",
                ),
            ],
            review,
        )

        self.assertTrue(any(
            finding["id"] == "LEVEL-003"
            and finding["final_status"] == "PENDIENTE"
            for finding in review["findings"]
        ))

    def test_assumed_wall_thickness_is_reported_as_an_assumption(self):
        review = new_review(b"DXF", "plan.dxf")
        wall = SimpleNamespace(
            ifc_class="IfcWall",
            handle="WALL-1",
            psets={
                "BIMPro_Wall": {
                    "Thickness_m": 0.12,
                    "ThicknessSource": "DEFAULT_ASSUMPTION",
                },
                "BIMPro_Source": {
                    "DimensionStatus": "ASSUMED_DEFAULT_THICKNESS_AND_LEVEL_HEIGHT",
                },
            },
            verts=[],
        )

        review_walls(None, [wall], review)

        self.assertEqual(review["wall_thicknesses_m"], [])
        self.assertEqual(
            review["assumed_wall_thicknesses"],
            [{"handle": "WALL-1", "thickness_m": 0.12}],
        )
        self.assertIn(
            "WALL-THICKNESS-ASSUMED",
            {finding["id"] for finding in review["findings"]},
        )

    def test_ifc_verification_and_embedded_review_pset(self):
        storeys = [
            Storey(
                "Planta Baja", 0.0, 2.7, "DXF_LEVEL_ELEVATION",
                "DXF_LEVEL_ELEVATION",
            ),
            Storey(
                "Planta Alta", 2.7, 5.4, "DXF_LEVEL_ELEVATION",
                "DXF_LEVEL_ELEVATION",
            ),
        ]
        wall = MeshRec(
            name="Muro nivel 2",
            category="Muros",
            ifc_class="IfcWall",
            storey="Planta Alta",
            elev=2.7,
            color=(1.0, 1.0, 1.0, 0.0),
            verts=[
                (0.0, 0.0, 2.7), (5.0, 0.0, 2.7),
                (5.0, 0.12, 2.7), (0.0, 0.12, 2.7),
                (0.0, 0.0, 5.4), (5.0, 0.0, 5.4),
                (5.0, 0.12, 5.4), (0.0, 0.12, 5.4),
            ],
            tris=[
                (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
            ],
            psets={"BIMPro_Source": {"Origin": "DXF", "CapaDXF": "NIVEL-02-MURO"}},
            handle="WALL-2",
        )
        review = new_review(b"DXF", "plan.dxf")
        review["summary"] = {"entities_read": 1, "elements_created": 1}

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "review.ifc"
            build_ifc([wall], storeys, "Test", "Tester", "Test", str(output), twin=False)
            checks = review_ifc_file(str(output), review, [wall], storeys)
            self.assertTrue(all(status == "pass" for status in checks.values()))

            embed_conversion_review(str(output), review)
            final_checks = review_ifc_file(str(output), review, [wall], storeys)
            self.assertTrue(all(status == "pass" for status in final_checks.values()))
            model = ifcopenshell.open(str(output))
            project = model.by_type("IfcProject")[0]
            project_psets = ifcopenshell.util.element.get_psets(project)

        self.assertIn("Pset_ConversionReview", project_psets)
        embedded_report = json.loads(
            project_psets["Pset_ConversionReview"]["ReviewJSON"],
        )
        self.assertEqual(embedded_report["gate"]["state"], "LISTO_PARA_REVISION")
        self.assertIsNone(embedded_report["ifc_sha256"])
        self.assertIn("LevelsJSON", project_psets["Pset_ConversionReview"])
        self.assertEqual(evaluate_gate(review)["state"], "LISTO_PARA_REVISION")


if __name__ == "__main__":
    unittest.main()
