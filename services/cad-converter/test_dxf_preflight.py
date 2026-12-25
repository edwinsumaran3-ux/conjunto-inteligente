import unittest
from types import SimpleNamespace

import ezdxf

from dxf_preflight import analyze_dxf_document, validate_unit_selection
from sanitation_assessment import build_sanitation_assessment


class DxfPreflightTests(unittest.TestCase):
    def test_distinguishes_r12_3d_polylines_and_polyfaces_in_preflight(self):
        document = ezdxf.new("R12")
        modelspace = document.modelspace()
        modelspace.add_polyline3d(
            [(0, 0, -1), (2, 0, 0)],
            dxfattribs={"layer": "VIGAS"},
        )
        polyface = modelspace.add_polyface(dxfattribs={"layer": "MUROS"})
        polyface.append_face([
            (0, 0, 0), (2, 0, 0), (2, 1, 1), (0, 1, 1),
        ])

        report = analyze_dxf_document(document, "r12.dxf", b"fixture")

        self.assertEqual(
            report["geometry_analysis"]["polyline_subtypes"],
            {"2d": 0, "3d": 1, "polyface": 1, "polygon_mesh": 0},
        )
        self.assertEqual(
            report["geometry_analysis"]["polyline_subtypes_by_layer"],
            {"MUROS": {"polyface": 1}, "VIGAS": {"3d": 1}},
        )
        self.assertEqual(report["geometry_analysis"]["open_polyline_count"], 1)

    def test_flags_a_dimension_conflicting_with_declared_millimetres(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (2.6, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_linear_dim(
            base=(0, 1),
            p1=(0, 0),
            p2=(2.6, 0),
            dxfattribs={"layer": "A-COTAS"},
        ).render()
        modelspace.add_linear_dim(
            base=(0, 2),
            p1=(0, 0),
            p2=(2.6, 0),
            dxfattribs={"layer": "A-COTAS"},
        ).render()
        modelspace.add_linear_dim(
            base=(0, 3),
            p1=(0, 0),
            p2=(2.6, 0),
            dxfattribs={"layer": "A-COTAS"},
        ).render()

        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        self.assertEqual(report["unit_analysis"]["status"], "NEEDS_REVIEW")
        self.assertEqual(report["unit_analysis"]["alternative_hypothesis"]["interpretation"], "m")
        self.assertEqual(report["unit_analysis"]["recommended_unit"], "m")
        self.assertIn("UNIT_INTERPRETATION_NEEDS_CONFIRMATION", report["blocking_issues"])
        self.assertEqual(report["status"], "NEEDS_REVIEW")

    def test_does_not_recommend_a_unit_from_too_few_dimensions(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_linear_dim(
            base=(0, 1),
            p1=(0, 0),
            p2=(2.6, 0),
            dxfattribs={"layer": "A-COTAS"},
        ).render()

        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        self.assertEqual(report["unit_analysis"]["dimension_count"], 1)
        self.assertIsNone(report["unit_analysis"]["recommended_unit"])
        self.assertIsNone(report["unit_analysis"]["recommendation_reason"])

    def test_scale_recommendation_weights_all_measurements_not_evidence_categories(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        for offset in range(1, 11):
            modelspace.add_linear_dim(
                base=(0, offset),
                p1=(0, 0),
                p2=(2.6, 0),
                dxfattribs={"layer": "A-COTAS"},
            ).render()
        door_block = document.blocks.new("DOOR")
        door_block.add_line((0, 0), (900, 0))
        modelspace.add_blockref("DOOR", (0, 0), dxfattribs={"layer": "A-DOOR"})

        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        self.assertEqual(report["unit_analysis"]["recommended_unit"], "m")
        self.assertEqual(
            report["unit_analysis"]["scale_evidence"]["scores"]["m"]["score"],
            0.9091,
        )

    def test_scale_with_conflicting_evidence_does_not_choose_between_close_factors(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        for offset, length in enumerate((2.6, 2.6, 2600), 1):
            modelspace.add_linear_dim(
                base=(0, offset),
                p1=(0, 0),
                p2=(length, 0),
                dxfattribs={"layer": "A-COTAS"},
            ).render()

        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        self.assertIsNone(report["unit_analysis"]["recommended_unit"])
        self.assertEqual(
            report["unit_analysis"]["scale_evidence"]["confidence"],
            "BAJA",
        )
        self.assertIn("evidencia", report["unit_analysis"]["recommendation_reason"])

    def test_keeps_mixed_door_window_layer_ambiguous_but_exempts_named_blocks(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        door_block = document.blocks.new("puerta 0.90")
        door_block.add_line((0, 0), (0.9, 0))
        window_block = document.blocks.new("bloque sin clasificar")
        window_block.add_line((0, 0), (1.2, 0))
        modelspace = document.modelspace()
        modelspace.add_blockref("puerta 0.90", (0, 0), dxfattribs={"layer": "A-PUERTASVENTANAS"})
        modelspace.add_blockref("bloque sin clasificar", (2, 0), dxfattribs={"layer": "A-PUERTASVENTANAS"})

        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        self.assertEqual(report["layer_analysis"]["ambiguous_layer_names"], ["A-PUERTASVENTANAS"])
        self.assertEqual(report["layer_analysis"]["ambiguous_entity_count"], 1)
        self.assertEqual(report["layer_analysis"]["ambiguous_entities"][0]["block_name"], "bloque sin clasificar")
        self.assertIn("MIXED_SEMANTIC_LAYERS_NEED_REVIEW", report["blocking_issues"])

    def test_auto_selection_rejects_units_not_supported_by_preflight(self):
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
        report = analyze_dxf_document(document, "plan.dxf", b"fixture")

        validate_unit_selection(report, "mm", "automatic")
        validate_unit_selection(report, "header", "automatic")
        validate_unit_selection(report, "m", "automatic")

    def test_sanitation_assessment_never_marks_a_draft_as_contract_budget_ready(self):
        preflight = {
            "source": {"filename": "plan.dxf", "sha256": "a" * 64, "entity_count_modelspace": 10},
            "discipline_coverage": {
                "structure": {"status": "NOT_DETECTED"},
                "mep": {"status": "NOT_DETECTED"},
            },
            "layer_analysis": {"ambiguous_entity_count": 2},
        }
        exclusions = {
            "excluded_entity_count": 3,
            "excluded_entity_reason_counts": {"MIXED_LAYER_CLASSIFICATION": 2},
            "excluded_entities": [],
            "excluded_entities_truncated": False,
        }
        unit = {
            "status": "AUTO_SELECTED_FROM_DIMENSION_EVIDENCE",
            "selected_interpretation": "m",
            "factor_to_meters": 1.0,
            "selection_mode": "automatic",
        }
        assessment = build_sanitation_assessment(
            preflight, [], exclusions, unit, "none",
            {"element_count": 0, "material_specified_count": 0},
        )

        self.assertEqual(assessment["contract_budget_eligibility"], "NOT_READY")
        self.assertEqual(assessment["unresolved"]["gap_count"], 9)
        gap_ids = {gap["id"] for gap in assessment["unresolved"]["gaps"]}
        self.assertIn("STRUCTURAL_DISCIPLINE_NOT_EVIDENCED", gap_ids)
        self.assertIn("MEP_DISCIPLINE_NOT_EVIDENCED", gap_ids)
        self.assertIn("DOORS_NOT_MODELED", gap_ids)
        self.assertIn("WINDOWS_NOT_MODELED", gap_ids)
        self.assertIn("MARKET_PRICES_AND_COST_BUILDUP", gap_ids)
        cost_gap = next(
            gap for gap in assessment["unresolved"]["gaps"]
            if gap["id"] == "MARKET_PRICES_AND_COST_BUILDUP"
        )
        self.assertEqual(cost_gap["status"], "NOT_RUN_FOR_THIS_CONVERSION")
        self.assertIn("catálogo de materiales y precios", cost_gap["finding"])

    def test_sanitation_assessment_distinguishes_conceptual_mep_from_physical_networks(self):
        preflight = {
            "source": {"filename": "plan.dxf", "sha256": "a" * 64, "entity_count_modelspace": 10},
            "discipline_coverage": {
                "structure": {"status": "NOT_DETECTED"},
                "mep": {"status": "NOT_DETECTED"},
            },
            "layer_analysis": {"ambiguous_entity_count": 0},
        }
        unit = {
            "status": "AUTO_SELECTED_FROM_DIMENSION_EVIDENCE",
            "selected_interpretation": "m",
            "factor_to_meters": 1.0,
            "selection_mode": "automatic",
        }
        proposal = {
            "discipline": "water",
            "name": "Agua potable y sanitaria",
            "proposal": "Separar conceptualmente agua potable y evacuación sanitaria.",
            "missing_inputs": "Puntos, caudales, diámetros y conexiones.",
        }

        assessment = build_sanitation_assessment(
            preflight, [], {}, unit, "none",
            {"element_count": 0, "material_specified_count": 0},
            [proposal],
        )

        gaps = assessment["unresolved"]["gaps"]
        mep_gap = next(gap for gap in gaps if gap["id"] == "MEP_WATER_DESIGN_REQUIRED")
        self.assertEqual(mep_gap["status"], "CONCEPTUAL_PENDING_REVIEW")
        self.assertIn("No se generaron rutas ni componentes físicos", mep_gap["finding"])
        self.assertEqual(assessment["generated"]["mep_system_proposals"], [proposal])

    def test_sanitation_marks_generated_openings_and_mep_as_review_not_missing(self):
        preflight = {
            "source": {"filename": "house.dxf", "sha256": "a" * 64, "entity_count_modelspace": 10},
            "discipline_coverage": {
                "structure": {"status": "EVIDENCE_FOUND"},
                "mep": {"status": "NOT_DETECTED"},
            },
            "layer_analysis": {"ambiguous_entity_count": 0},
        }
        generated_psets = {
            "BIMPro_AutoGeneration": {
                "Profile": "RESIDENTIAL_GENERIC_TWO_STOREY",
                "ControlReady": False,
            },
        }
        records = [
            SimpleNamespace(category="Puertas", ifc_class="IfcDoor", psets=generated_psets),
            SimpleNamespace(category="Ventanas", ifc_class="IfcWindow", psets=generated_psets),
            SimpleNamespace(category="Cubiertas", ifc_class="IfcRoof", psets=generated_psets),
        ]
        proposal = {
            "discipline": "water",
            "name": "Agua potable y sanitaria",
            "proposal": "Separar conceptualmente agua potable y evacuación sanitaria.",
            "missing_inputs": "Puntos, caudales, diámetros y conexiones.",
            "component_count": 4,
            "route_count": 2,
            "routes_generated": True,
            "control_ready": False,
        }

        assessment = build_sanitation_assessment(
            preflight,
            records,
            {},
            {"status": "HEADER_USED", "selected_interpretation": "mm"},
            "none",
            {"element_count": 3, "material_specified_count": 3},
            [proposal],
        )
        gaps = {gap["id"]: gap for gap in assessment["unresolved"]["gaps"]}

        self.assertEqual(gaps["MEP_WATER_DESIGN_REQUIRED"]["severity"], "REVIEW_REQUIRED")
        self.assertEqual(gaps["DOORS_AUTO_GENERATED_REVIEW"]["severity"], "REVIEW_REQUIRED")
        self.assertEqual(gaps["WINDOWS_AUTO_GENERATED_REVIEW"]["severity"], "REVIEW_REQUIRED")
        self.assertIn("AUTO_GENERATED", gaps["ROOF_AND_SLAB_DESIGN"]["status"])
        self.assertEqual(
            assessment["generated"]["auto_completion"]["element_count"],
            len(records),
        )
        self.assertEqual(assessment["contract_budget_eligibility"], "NOT_READY")


if __name__ == "__main__":
    unittest.main()
