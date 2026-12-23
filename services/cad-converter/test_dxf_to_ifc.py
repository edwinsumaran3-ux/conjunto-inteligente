import math
import tempfile
import unittest
from pathlib import Path

import ezdxf
import ifcopenshell
import ifcopenshell.util.placement
from ifcopenshell.validate import json_logger, validate

from dxf_to_ifc import ConversionOptions, convert_dxf_to_ifc


def make_dxf() -> bytes:
    document = ezdxf.new("R2018", setup=True)
    document.units = ezdxf.units.MM
    modelspace = document.modelspace()
    modelspace.add_line((0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"})
    modelspace.add_lwpolyline(
        [(0, 0), (5000, 0), (5000, 4000), (0, 4000), (0, 0)],
        dxfattribs={"layer": "A-POLIGONO"},
    )
    modelspace.add_lwpolyline(
        [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
        close=True,
        dxfattribs={"layer": "LOSA-PISO NIVEL 1"},
    )
    modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (0, 5000), "layer": "A-TEXTOS AREAS"})
    modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (8000, 5000), "layer": "A-TEXTOS AREAS"})
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "input.dxf"
        with path.open("w", encoding="cp1252") as stream:
            document.write(stream)
        return path.read_bytes()


class DxfToIfcTests(unittest.TestCase):
    def test_creates_valid_ifc4_with_draft_provenance(self):
        output, report = convert_dxf_to_ifc(make_dxf(), "plan.dxf")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.ifc"
            path.write_bytes(output)
            model = ifcopenshell.open(str(path))
        self.assertEqual(model.schema, "IFC4")
        self.assertEqual(report["status"], "DRAFT")
        self.assertEqual(report["quality"], "REVIEW_REQUIRED")
        self.assertEqual(report["quality_gate"]["pending_count"], 0)
        self.assertEqual(report["source_units"], "MILLIMETRE")
        self.assertGreater(report["converted_entity_count"], 0)
        self.assertGreater(len(model.by_type("IfcWall")), 0)
        self.assertGreater(len(model.by_type("IfcSpace")), 0)
        self.assertEqual([storey.Name for storey in model.by_type("IfcBuildingStorey")], ["Planta Baja", "Planta Alta"])
        self.assertGreater(len(model.by_type("IfcSlab")), 0)

    def test_only_explicit_closed_slab_layers_create_slabs(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "A-POLIGONO"},
        )
        modelspace.add_ellipse(
            center=(2500, 2000),
            major_axis=(1000, 0),
            ratio=0.5,
            start_param=0,
            end_param=math.pi,
            dxfattribs={"layer": "LOSA-CUBIERTA NIVEL 1"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "no-slab.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            output, report = convert_dxf_to_ifc(path.read_bytes(), path.name)
            ifc_path = Path(directory) / "no-slab.ifc"
            ifc_path.write_bytes(output)
            model = ifcopenshell.open(str(ifc_path))

        self.assertEqual(len(model.by_type("IfcSlab")), 0)
        self.assertEqual(report["inferred_counts"].get("IfcSlab", 0), 0)
        self.assertEqual(report["skipped_candidate_count"], 1)

    def test_quality_gate_counts_a_skipped_invalid_candidate_only_once(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_lwpolyline(
            [(0, 0), (1000, 0), (2000, 0)],
            close=True,
            dxfattribs={"layer": "LOSA-PISO NIVEL 1"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-slab.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            _, report = convert_dxf_to_ifc(path.read_bytes(), path.name)

        self.assertEqual(report["geometry_validation_failures"], 1)
        self.assertEqual(report["skipped_candidate_count"], 1)
        self.assertEqual(report["quality_gate"]["pending_count"], 1)

    def test_actual_z_splits_same_layer_into_distinct_ifc_levels(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line(
            (0, 0, 2.35), (5, 0, 2.35),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        modelspace.add_line(
            (0, 0, 5.05), (5, 0, 5.05),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        modelspace.add_lwpolyline(
            [(0, 0), (5, 0), (5, 4), (0, 4)],
            close=True,
            dxfattribs={"layer": "LOSA-ENTREPISO NIVEL 2", "elevation": 2.5},
        )
        modelspace.add_lwpolyline(
            [(0, 0), (5, 0), (5, 4), (0, 4)],
            close=True,
            dxfattribs={"layer": "LOSA-CUBIERTA NIVEL 2", "elevation": 5.2},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "actual-z.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            output, report = convert_dxf_to_ifc(
                path.read_bytes(),
                path.name,
                ConversionOptions(beam_width_m=0.2, beam_depth_m=0.3),
            )
            ifc_path = Path(directory) / "actual-z.ifc"
            ifc_path.write_bytes(output)
            model = ifcopenshell.open(str(ifc_path))
            validation = json_logger()
            validate(str(ifc_path), validation, express_rules=True)

        self.assertEqual(report["levels"], [
            {"name": "Nivel (Z=2.50 m)", "elevation_m": 2.5},
            {"name": "Cubierta (Z=5.20 m)", "elevation_m": 5.2},
        ])
        self.assertEqual(
            sorted(slab.PredefinedType for slab in model.by_type("IfcSlab")),
            ["FLOOR", "ROOF"],
        )
        self.assertEqual(validation.statements, [])
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        slab_bounds = {}
        for slab in model.by_type("IfcSlab"):
            vertices = ifcopenshell.geom.create_shape(settings, slab).geometry.verts
            slab_bounds[slab.PredefinedType] = (min(vertices[2::3]), max(vertices[2::3]))
        self.assertAlmostEqual(slab_bounds["FLOOR"][0], 2.5, places=3)
        self.assertAlmostEqual(slab_bounds["FLOOR"][1], 2.65, places=3)
        self.assertAlmostEqual(slab_bounds["ROOF"][0], 5.2, places=3)
        self.assertAlmostEqual(slab_bounds["ROOF"][1], 5.35, places=3)
        containment = {
            element.id(): relation.RelatingStructure.Name
            for relation in model.by_type("IfcRelContainedInSpatialStructure")
            for element in relation.RelatedElements
        }
        beam_levels = {
            containment[beam.id()]
            for beam in model.by_type("IfcBeam")
        }
        self.assertEqual(beam_levels, {"Nivel (Z=2.50 m)", "Cubierta (Z=5.20 m)"})
        beam_elevations = sorted(
            ifcopenshell.util.placement.get_local_placement(beam.ObjectPlacement)[2, 3]
            for beam in model.by_type("IfcBeam")
        )
        self.assertEqual(beam_elevations, [2.35, 5.05])

    def test_beams_without_source_or_configured_section_are_reported_not_fabricated(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_line(
            (0, 0, 2500), (5000, 0, 2500),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "beam-without-section.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            output, report = convert_dxf_to_ifc(path.read_bytes(), path.name)
            ifc_path = Path(directory) / "beam-without-section.ifc"
            ifc_path.write_bytes(output)
            model = ifcopenshell.open(str(ifc_path))

        self.assertEqual(len(model.by_type("IfcBeam")), 0)
        self.assertEqual(report["missing_beam_section_count"], 1)
        self.assertEqual(report["quality_gate"]["state"], "BORRADOR")

    def test_zero_z_with_conflicting_layer_is_flagged_when_source_has_real_levels(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line(
            (0, 0, 2.5), (5, 0, 2.5),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        modelspace.add_line(
            (0, 0, 5.2), (5, 0, 5.2),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        modelspace.add_line(
            (0, 0, 0), (5, 0, 0),
            dxfattribs={"layer": "VIGA NIVEL 2"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ambiguous-zero.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            _, report = convert_dxf_to_ifc(path.read_bytes(), path.name)

        self.assertEqual(report["ambiguous_zero_elevation_count"], 1)
        self.assertEqual(report["quality_gate"]["state"], "BORRADOR")

    def test_open_polylines_preserve_each_source_segment(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_lwpolyline(
            [(0, 0), (2000, 0), (2000, 3000)],
            dxfattribs={"layer": "A-MUROS"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "polyline.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            output, _ = convert_dxf_to_ifc(path.read_bytes(), path.name)
            ifc_path = Path(directory) / "polyline.ifc"
            ifc_path.write_bytes(output)
            model = ifcopenshell.open(str(ifc_path))

        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        shape = ifcopenshell.geom.create_shape(settings, model.by_type("IfcWall")[0])
        vertices = shape.geometry.verts
        xs, ys = vertices[0::3], vertices[1::3]
        self.assertAlmostEqual(min(xs), 0.0, places=3)
        self.assertAlmostEqual(max(xs), 2.075, places=3)
        self.assertAlmostEqual(min(ys), -0.075, places=3)
        self.assertAlmostEqual(max(ys), 3.0, places=3)

    def test_conversion_options_reject_nonpositive_and_nonfinite_dimensions(self):
        with self.assertRaisesRegex(ValueError, "positivo"):
            ConversionOptions(wall_height_m=0)
        with self.assertRaisesRegex(ValueError, "finito"):
            ConversionOptions(slab_thickness_m=float("nan"))

    def test_semantic_layers_create_structural_ifc_entities_and_skip_annotations(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        for floor_number in (1, 2):
            prefix = f"NIVEL-{floor_number:02d}-"
            modelspace.add_lwpolyline(
                [(0, 0), (6000, 0), (6000, 5000), (0, 5000)],
                close=True,
                dxfattribs={"layer": prefix + "ARQ-ESPACIOS"},
            )
            modelspace.add_line(
                (0, 0), (6000, 0), dxfattribs={"layer": prefix + "ARQ-MUROS"},
            )
            modelspace.add_circle(
                (3000, 2500), 150, dxfattribs={"layer": prefix + "EST-COLUMNAS"},
            )
        modelspace.add_line((3000, -500), (3000, 5500), dxfattribs={"layer": "EJES"})
        modelspace.add_lwpolyline(
            [(-500, -1000), (6500, -1000), (6500, -800), (-500, -800)],
            close=True,
            dxfattribs={"layer": "COTAS"},
        )
        modelspace.add_text(
            "BIM_LEVEL_ELEVATION:01=0.0000",
            dxfattribs={"layer": "TEXTOS"},
        )
        modelspace.add_text(
            "BIM_LEVEL_ELEVATION:02=4.1500",
            dxfattribs={"layer": "TEXTOS"},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "semantic.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            output, report = convert_dxf_to_ifc(path.read_bytes(), "semantic.dxf")
            model_path = Path(directory) / "semantic.ifc"
            model_path.write_bytes(output)
            model = ifcopenshell.open(str(model_path))

        self.assertGreater(len(model.by_type("IfcWall")), 0)
        self.assertGreater(len(model.by_type("IfcColumn")), 0)
        self.assertGreater(len(model.by_type("IfcSpace")), 0)
        storeys = sorted(model.by_type("IfcBuildingStorey"), key=lambda item: item.Elevation)
        self.assertEqual([storey.Name for storey in storeys], ["Planta Baja", "Planta 2"])
        self.assertEqual([storey.Elevation for storey in storeys], [0.0, 4.15])
        self.assertEqual(report["excluded_annotation_entity_count"], 4)

    def test_requires_declared_units(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = 0
        document.modelspace().add_line((0, 0), (1, 1), dxfattribs={"layer": "A-MUROS"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            with self.assertRaisesRegex(ValueError, "unidades"):
                convert_dxf_to_ifc(path.read_bytes(), "plan.dxf")


if __name__ == "__main__":
    unittest.main()
