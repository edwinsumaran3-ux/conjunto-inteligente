import tempfile
import unittest
from pathlib import Path

import ezdxf
import ifcopenshell

from dxf_to_ifc import convert_dxf_to_ifc


def make_dxf() -> bytes:
    document = ezdxf.new("R2018", setup=True)
    document.units = ezdxf.units.MM
    modelspace = document.modelspace()
    modelspace.add_line((0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"})
    modelspace.add_lwpolyline(
        [(0, 0), (5000, 0), (5000, 4000), (0, 4000), (0, 0)],
        dxfattribs={"layer": "A-POLIGONO"},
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
