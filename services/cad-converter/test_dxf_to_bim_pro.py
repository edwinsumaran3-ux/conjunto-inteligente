import base64
import json
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import ezdxf
import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
import ifcopenshell.util.placement
import numpy
from ifcopenshell.validate import json_logger, validate, validate_guid

from dxf_to_bim_pro import (
    DEFAULT_RULES,
    MeshRec,
    Storey,
    build_ifc,
    build_takeoff,
    build_viewer_payload,
    default_storeys,
    extract_meshes,
    geometry_of,
    mesh_guid,
    render_viewer_html,
    stable_guid,
    validate_mep_ifc_model,
    _add_interfloor_support_beams_for_storeys,
    _add_provisional_roof_beams,
    _add_provisional_residential_slabs,
    _gable_roof_mesh,
    _floor_markers,
    _rule_for_element,
    match_rule,
    _storeys_from_level_layers,
    _storeys_from_source_z_geometry,
    _space_camera_views,
    _segment_walls_for_openings,
    _spiral_stair_geometry,
    storeys_from_dxf,
    unit_scale_to_meters,
)


def add_rectangle_wall_pairs(modelspace, x, y, width, height, thickness=120, layer="A-MUROS"):
    corners = [
        (x, y),
        (x + width, y),
        (x + width, y + height),
        (x, y + height),
    ]
    for index, start in enumerate(corners):
        end = corners[(index + 1) % len(corners)]
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = (dx * dx + dy * dy) ** 0.5
        offset = (-dy / length * thickness, dx / length * thickness)
        modelspace.add_line(start, end, dxfattribs={"layer": layer})
        modelspace.add_line(
            (start[0] + offset[0], start[1] + offset[1]),
            (end[0] + offset[0], end[1] + offset[1]),
            dxfattribs={"layer": layer},
        )


def make_dxf(directory: str) -> Path:
    document = ezdxf.new("R2018", setup=True)
    document.units = ezdxf.units.MM
    modelspace = document.modelspace()
    modelspace.add_lwpolyline(
        [(0, 0), (5000, 0), (5000, 4000), (0, 4000), (0, 0)],
        dxfattribs={"layer": "A-MUROS"},
    )
    modelspace.add_lwpolyline(
        [(500, 500), (4500, 500), (4500, 3500), (500, 3500), (500, 500)],
        dxfattribs={"layer": "A-ESPACIO"},
    )
    modelspace.add_lwpolyline(
        [(800, 800), (1200, 800), (1200, 1200), (800, 1200), (800, 800)],
        dxfattribs={"layer": "A-MOBILIARIO"},
    )
    modelspace.add_lwpolyline(
        [(1300, 1300), (1700, 1300), (1700, 1700), (1300, 1700), (1300, 1300)],
        dxfattribs={"layer": "B-MOBILIARIO"},
    )
    path = Path(directory) / "plan.dxf"
    with path.open("w", encoding="cp1252") as stream:
        document.write(stream)
    return path


def make_opening_wall_records(wall_centers_y=(0.0,), window_center_y=0.04):
    records = []
    for index, center_y in enumerate(wall_centers_y):
        half_thickness = 0.06
        y0, y1 = center_y - half_thickness, center_y + half_thickness
        records.append(MeshRec(
            name=f"Wall {index + 1}",
            category="Muros",
            ifc_class="IfcWall",
            storey="Planta Baja",
            elev=0.0,
            color=(1.0, 1.0, 1.0, 0.0),
            verts=[
                (0.0, y0, 0.0), (5.0, y0, 0.0),
                (5.0, y1, 0.0), (0.0, y1, 0.0),
                (0.0, y0, 2.7), (5.0, y0, 2.7),
                (5.0, y1, 2.7), (0.0, y1, 2.7),
            ],
            tris=[],
            psets={"BIMPro_Source": {"CapaDXF": "A-MUROS"}},
            handle=f"WALL-{index + 1}",
        ))
    records.append(MeshRec(
        name="Window",
        category="Ventanas",
        ifc_class="IfcWindow",
        storey="Planta Baja",
        elev=0.0,
        color=(1.0, 1.0, 1.0, 0.0),
        verts=[
            (2.0, window_center_y - 0.04, 0.9),
            (3.0, window_center_y - 0.04, 0.9),
            (3.0, window_center_y + 0.04, 0.9),
            (2.0, window_center_y + 0.04, 0.9),
            (2.0, window_center_y - 0.04, 2.1),
            (3.0, window_center_y - 0.04, 2.1),
            (3.0, window_center_y + 0.04, 2.1),
            (2.0, window_center_y + 0.04, 2.1),
        ],
        tris=[],
        psets={"BIMPro_Opening": {"OpeningType": "WINDOW"}},
        handle="WINDOW-1",
    ))
    return records


class DxfToBimProTests(unittest.TestCase):
    def test_invalid_insunits_value_does_not_abort_conversion(self):
        document = SimpleNamespace(header={"$INSUNITS": "invalid"})

        self.assertEqual(unit_scale_to_meters(document), 1.0)

    def test_structural_design_layers_keep_ifc_semantics(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_lwpolyline(
            [(0, 0), (0.4, 0), (0.4, 0.4), (0, 0.4)],
            close=True,
            dxfattribs={"layer": "STR-COL"},
        )
        modelspace.add_lwpolyline(
            [(-1.55, -1.55), (1.55, -1.55), (1.55, 1.55), (-1.55, 1.55)],
            close=True,
            dxfattribs={"layer": "STR-FOOT"},
        )
        modelspace.add_lwpolyline(
            [(0, -0.15), (6, -0.15), (6, 0.15), (0, 0.15)],
            close=True,
            dxfattribs={"layer": "STR-BEAM"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        self.assertEqual(
            {record.ifc_class for record in records},
            {"IfcColumn", "IfcFooting", "IfcBeam"},
        )
        self.assertEqual(
            {record.category for record in records},
            {"Columnas", "Cimentaciones", "Vigas"},
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "structural-layers.ifc"
            build_ifc(records, default_storeys(), "Structural layers", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        self.assertEqual(len(model.by_type("IfcColumn")), 1)
        self.assertEqual(len(model.by_type("IfcFooting")), 1)
        self.assertEqual(len(model.by_type("IfcBeam")), 1)

    def test_source_slab_layers_export_floor_and_roof_predefined_types(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        layers = {
            "LOSA-ENTREPISO NIVEL 2": "FLOOR",
            "LOSA-CUBIERTA NIVEL 2": "ROOF",
            "LOSA-OTRA NIVEL 2": None,
        }
        for index, layer in enumerate(layers):
            modelspace.add_lwpolyline(
                [(0, 0), (2, 0), (2, 2), (0, 2)],
                close=True,
                dxfattribs={"layer": layer, "elevation": index * 3.0},
            )

        storeys = default_storeys()
        records = extract_meshes(
            document, DEFAULT_RULES, storeys, roof_configuration="none",
        )
        slabs = {
            record.psets["BIMPro_Source"]["CapaDXF"]: record
            for record in records
            if record.ifc_class == "IfcSlab"
        }
        self.assertEqual(set(slabs), set(layers))
        for layer, predefined_type in layers.items():
            self.assertEqual(
                slabs[layer].psets["BIMPro_Source"].get("IfcPredefinedType"),
                predefined_type,
            )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "source-slab-types.ifc"
            build_ifc(records, storeys, "Source slabs", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        exported_types = {}
        for slab in model.by_type("IfcSlab"):
            source = ifcopenshell.util.element.get_psets(slab)["BIMPro_Source"]
            exported_types[source["CapaDXF"]] = slab.PredefinedType
        self.assertEqual(exported_types, {
            "LOSA-ENTREPISO NIVEL 2": "FLOOR",
            "LOSA-CUBIERTA NIVEL 2": "ROOF",
            "LOSA-OTRA NIVEL 2": "NOTDEFINED",
        })

    def test_recognizes_common_second_floor_text_markers(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PRIMER PISO", dxfattribs={"insert": (0, 0)})
        modelspace.add_text("SEGUNDO PISO", dxfattribs={"insert": (10000, 10000)})

        markers = _floor_markers(document, 0.001, default_storeys())

        self.assertEqual(
            {marker[2].name for marker in markers},
            {"Planta Baja", "Planta Alta"},
        )

    def test_semantic_level_layers_build_multistorey_ifc_with_shared_xy_alignment(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        for floor_number in (1, 2):
            prefix = f"NIVEL-{floor_number:02d}-"
            modelspace.add_line(
                (0, 0), (6000, 0),
                dxfattribs={"layer": prefix + "ARQ-MUROS"},
            )
            modelspace.add_lwpolyline(
                [(500, 500), (5500, 500), (5500, 4500), (500, 4500)],
                close=True,
                dxfattribs={"layer": prefix + "ARQ-ESPACIOS"},
            )
        modelspace.add_text(
            "BIM_LEVEL_ELEVATION:01=0.0000",
            dxfattribs={"layer": "TEXTOS"},
        )
        modelspace.add_text(
            "BIM_LEVEL_ELEVATION:02=4.1500",
            dxfattribs={"layer": "TEXTOS"},
        )

        storeys = _storeys_from_level_layers(document)
        records = extract_meshes(document, DEFAULT_RULES, default_storeys())
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "semantic-levels-test.ifc"
            build_ifc(records, storeys, "Semantic levels", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        self.assertEqual([storey.name for storey in storeys], ["Planta Baja", "Planta Alta", "Azotea"])
        self.assertEqual(
            {(record.storey, record.elev) for record in records},
            {("Planta Baja", 0.0), ("Planta Alta", 4.15)},
        )
        self.assertEqual(
            [(storey.Name, storey.Elevation) for storey in sorted(model.by_type("IfcBuildingStorey"), key=lambda item: item.Elevation)],
            [("Planta Baja", 0.0), ("Planta Alta", 4.15)],
        )

    def test_explicit_level_elevations_apply_without_numbered_layers(self):
        document = ezdxf.new("R2018", setup=True)
        document.modelspace().add_text("BIM_LEVEL_ELEVATION:01=0.000")
        document.modelspace().add_text("BIM_LEVEL_ELEVATION:02=2.700")

        storeys = storeys_from_dxf(document, default_storeys())

        self.assertEqual(
            [(storey.name, storey.elev) for storey in storeys],
            [("Planta Baja", 0.0), ("Planta Alta", 2.7), ("Azotea", 5.4)],
        )

    def test_actual_z_overrides_repeated_layer_level_and_updates_shared_storeys(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for elevation in (-0.35, 2.35, 5.05):
            modelspace.add_line(
                (0, 0, elevation), (2, 0, elevation),
                dxfattribs={"layer": "VIGA NIVEL 2"},
            )
        for layer, elevation in (
            ("LOSA-ENTREPISO NIVEL 2", 2.5),
            ("LOSA-CUBIERTA NIVEL 2", 5.2),
        ):
            modelspace.add_lwpolyline(
                [(0, 0), (2, 0), (2, 2), (0, 2)],
                close=True,
                dxfattribs={"layer": layer, "elevation": elevation},
            )

        storeys = storeys_from_dxf(document, default_storeys())
        records = extract_meshes(
            document, DEFAULT_RULES, storeys, unit_override="m",
        )
        beams = sorted(
            (record for record in records if record.ifc_class == "IfcBeam"),
            key=lambda record: record.elev,
        )
        slabs = [record for record in records if record.ifc_class == "IfcSlab"]

        self.assertEqual(
            [(storey.name, storey.elev) for storey in storeys],
            [("Planta Baja", -0.35), ("Planta Alta", 2.35), ("Azotea", 5.05)],
        )
        self.assertEqual(
            [(beam.storey, beam.elev) for beam in beams],
            [
                ("Planta Baja", -0.35),
                ("Planta Alta", 2.35),
                ("Azotea", 5.05),
            ],
        )
        self.assertEqual(
            {slab.storey for slab in slabs},
            {"Planta Alta", "Azotea"},
        )
        self.assertTrue(all(
            record.psets["BIMPro_Source"]["LevelAssignment"] == "SOURCE_GEOMETRY_Z"
            for record in beams + slabs
        ))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "actual-z-levels.ifc"
            build_ifc(records, storeys, "Actual Z levels", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))
        self.assertEqual(
            [(storey.Name, storey.Elevation) for storey in sorted(
                model.by_type("IfcBuildingStorey"),
                key=lambda item: item.Elevation,
            )],
            [("Planta Baja", -0.35), ("Planta Alta", 2.35), ("Azotea", 5.05)],
        )
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        beam_bottoms = sorted(
            min(ifcopenshell.geom.create_shape(settings, beam).geometry.verts[2::3])
            for beam in model.by_type("IfcBeam")
        )
        for actual, expected in zip(beam_bottoms, [-0.35, 2.35, 5.05]):
            self.assertAlmostEqual(actual, expected, places=3)
        slab_bottoms = sorted(
            min(ifcopenshell.geom.create_shape(settings, slab).geometry.verts[2::3])
            for slab in model.by_type("IfcSlab")
        )
        for actual, expected in zip(slab_bottoms, [2.5, 5.2]):
            self.assertAlmostEqual(actual, expected, places=3)

    def test_source_z_level_inference_ignores_column_and_wall_evidence(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for elevation in (-0.35, 2.35, 5.05):
            modelspace.add_line(
                (0, 0, elevation), (2, 0, elevation),
                dxfattribs={"layer": "VIGA NIVEL 2"},
            )
        for layer, elevation in (
            ("LOSA-ENTREPISO NIVEL 2", 2.5),
            ("LOSA-CUBIERTA NIVEL 2", 5.2),
        ):
            modelspace.add_lwpolyline(
                [(0, 0), (2, 0), (2, 2), (0, 2)],
                close=True,
                dxfattribs={"layer": layer, "elevation": elevation},
            )
        modelspace.add_3dface(
            [(0, 0, -0.8), (1, 0, -0.8), (1, 1, 2.5), (0, 1, 2.5)],
            dxfattribs={"layer": "COLUMNA NIVEL 1"},
        )
        modelspace.add_line(
            (0, 0, 0), (2, 0, 0),
            dxfattribs={"layer": "MURO-EXT NIVEL 1"},
        )
        modelspace.add_line(
            (0, 0, 2.7), (2, 0, 2.7),
            dxfattribs={"layer": "MURO-EXT NIVEL 2"},
        )

        storeys = _storeys_from_source_z_geometry(document, DEFAULT_RULES, 1.0)

        self.assertEqual(
            [(storey.name, storey.elev) for storey in storeys],
            [
                ("Planta Baja", -0.35),
                ("Planta Alta", 2.35),
                ("Azotea", 5.05),
            ],
        )

    def test_pxx_plan_linework_is_preserved_as_curve_proxy(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_lwpolyline(
            [(0, 0), (2, 0), (2, 2)],
            dxfattribs={"layer": "P04_NEGRO"},
        )
        modelspace.add_lwpolyline(
            [(10, 10), (12, 10)],
            dxfattribs={"layer": "P04_NEGRO"},
        )

        storeys = storeys_from_dxf(document, default_storeys())
        records = extract_meshes(
            document, DEFAULT_RULES, storeys, unit_override="m",
        )

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].category, "Geometría CAD preservada")
        self.assertEqual(records[0].ifc_class, "IfcBuildingElementProxy")
        self.assertEqual(len(records[0].lines), 3)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "pxx-linework.ifc"
            build_ifc(records, storeys, "Pxx linework", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        proxy = model.by_type("IfcBuildingElementProxy")[0]
        self.assertEqual(
            proxy.Representation.Representations[0].RepresentationType,
            "Curve3D",
        )
        self.assertEqual(len(model.by_type("IfcIndexedPolyCurve")), 1)
        polycurve = model.by_type("IfcIndexedPolyCurve")[0]
        self.assertEqual(len(polycurve.Segments), 3)

    def test_pxx_architecture_plan_creates_3d_walls_and_roof(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for layer in ("P01_NEGRO", "P02_NEGRO"):
            modelspace.add_lwpolyline(
                [(0, 0), (5, 0)],
                dxfattribs={"layer": layer},
            )
            modelspace.add_lwpolyline(
                [(0, 0.12), (5, 0.12)],
                dxfattribs={"layer": layer},
            )
        for start, end in (
            ((0, 0), (5, 0)),
            ((5, 0), (5, 4)),
            ((5, 4), (0, 4)),
            ((0, 4), (0, 0)),
        ):
            modelspace.add_lwpolyline(
                [start, end],
                dxfattribs={"layer": "P03_NEGRO"},
            )

        storeys = storeys_from_dxf(document, default_storeys())
        records = extract_meshes(
            document, DEFAULT_RULES, storeys, unit_override="m",
            roof_configuration="none",
        )
        walls = [record for record in records if record.ifc_class == "IfcWall"]
        roofs = [record for record in records if record.ifc_class == "IfcSlab"]

        self.assertEqual(
            [(storey.name, storey.elev) for storey in storeys],
            [
                ("Planta Baja", 0.0),
                ("Planta Alta", 2.7),
                ("Azotea", 5.2),
            ],
        )
        self.assertEqual(len(walls), 2)
        self.assertEqual(
            {wall.storey for wall in walls},
            {"Planta Baja", "Planta Alta"},
        )
        self.assertEqual(len(roofs), 1)
        self.assertEqual(roofs[0].storey, "Azotea")
        self.assertEqual(
            sorted(
                round(max(point[2] for point in wall.verts) - wall.elev, 2)
                for wall in walls
            ),
            [2.5, 2.7],
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "pxx-3d-house.ifc"
            build_ifc(records, storeys, "Pxx 3D house", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        self.assertEqual(len(model.by_type("IfcWall")), 2)
        self.assertEqual(len(model.by_type("IfcSlab")), 1)
        self.assertEqual(len(model.by_type("IfcBuildingStorey")), 3)

    def test_no_level_evidence_uses_one_storey_instead_of_default_three(self):
        document = ezdxf.new("R2018", setup=True)

        storeys = storeys_from_dxf(document, default_storeys())

        self.assertEqual(
            [(storey.name, storey.elev) for storey in storeys],
            [("Planta Baja", 0.0)],
        )
        self.assertEqual(storeys[0].source, "SINGLE_LEVEL_ASSUMPTION")

    def test_layer_levels_with_zero_z_are_explicitly_marked_as_2d_assumptions(self):
        document = ezdxf.new("R2018", setup=True)
        document.modelspace().add_line(
            (0, 0), (2, 0), dxfattribs={"layer": "VIGA NIVEL 1"},
        )
        document.modelspace().add_line(
            (0, 1), (2, 1), dxfattribs={"layer": "VIGA NIVEL 2"},
        )

        storeys = storeys_from_dxf(document, default_storeys())

        self.assertEqual(
            [storey.source for storey in storeys[:2]],
            ["LAYER_NUMBER_2D_ASSUMPTION"] * 2,
        )

    def test_spatial_floor_labels_split_side_by_side_layouts(self):
        document = ezdxf.new("R2018", setup=True)
        document.modelspace().add_text(
            "PLANTA BAJA", dxfattribs={"insert": (0, 0)},
        )
        document.modelspace().add_text(
            "PLANTA ALTA", dxfattribs={"insert": (20, 0)},
        )

        storeys = storeys_from_dxf(document)
        markers = _floor_markers(document, 1.0, storeys)

        self.assertEqual(
            [storey.name for storey in storeys],
            ["Planta Baja", "Planta Alta"],
        )
        self.assertEqual({marker[2].name for marker in markers}, {"Planta Baja", "Planta Alta"})
        self.assertEqual(storeys[1].source, "TEXT_LABEL_2D_ASSUMPTION")

    def test_ifc_places_absolute_upper_floor_geometry_at_declared_elevation(self):
        storeys = [
            Storey("Planta Baja", 0.0, 2.7),
            Storey("Planta Alta", 2.7, 5.4),
        ]
        vertices = [
            (0.0, 0.0, 2.7), (5.0, 0.0, 2.7),
            (5.0, 0.12, 2.7), (0.0, 0.12, 2.7),
            (0.0, 0.0, 5.4), (5.0, 0.0, 5.4),
            (5.0, 0.12, 5.4), (0.0, 0.12, 5.4),
        ]
        triangles = [
            (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
            (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
        ]
        wall = MeshRec(
            name="Upper wall",
            category="Muros",
            ifc_class="IfcWall",
            storey="Planta Alta",
            elev=2.7,
            color=(1.0, 1.0, 1.0, 0.0),
            verts=vertices,
            tris=triangles,
            psets={"BIMPro_Source": {"CapaDXF": "NIVEL-02-MURO"}},
            handle="UPPER-WALL",
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "upper-floor.ifc"
            build_ifc([wall], storeys, "Upper floor", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))

        element = model.by_type("IfcWall")[0]
        placement = ifcopenshell.util.placement.get_local_placement(
            element.ObjectPlacement,
        )
        shape = element.Representation.Representations[0].Items[0]
        world_z = [
            float(coordinate[2]) + placement[2][3]
            for coordinate in shape.Coordinates.CoordList
        ]
        self.assertAlmostEqual(min(world_z), 2.7)
        self.assertAlmostEqual(max(world_z), 5.4)

    def test_ignores_wall_hatch_patterns_as_annotation_geometry(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        for offset in (0, 500):
            document.modelspace().add_line(
                (offset, 0), (offset + 500, 0),
                dxfattribs={"layer": "A-WALL-PATT"},
            )
        document.modelspace().add_line(
            (1000, 0), (2500, 0),
            dxfattribs={"layer": "A-WALL"},
        )
        document.modelspace().add_line(
            (1000, 120), (2500, 120),
            dxfattribs={"layer": "A-WALL"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        walls = [record for record in records if record.category == "Muros"]
        self.assertEqual(len(walls), 1)
        self.assertEqual(walls[0].psets["BIMPro_Source"]["CapaDXF"], "A-WALL")

    def test_preserves_generic_mechanical_linework_without_importing_hatches_or_dimensions(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for index, layer in enumerate(("M-THIN", "M-VISIBLE", "M-HIDDEN")):
            modelspace.add_line((0, index), (2, index), dxfattribs={"layer": layer})
        modelspace.add_line((0, 4), (2, 4), dxfattribs={"layer": "A-WALL-PATT"})
        modelspace.add_line((0, 5), (2, 5), dxfattribs={"layer": "A-DIMS"})

        stats = {}
        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), "m", stats=stats)

        self.assertEqual(len(records), 3)
        self.assertEqual(stats["preserved_generic_geometry_count"], 3)
        self.assertTrue(all(
            record.ifc_class == "IfcBuildingElementProxy"
            and record.category == "Geometría CAD preservada"
            and record.psets["BIMPro_Source"]["RequiresProfessionalReview"]
            for record in records
        ))
        self.assertEqual(
            {record.psets["BIMPro_Source"]["CapaDXF"] for record in records},
            {"M-THIN", "M-VISIBLE", "M-HIDDEN"},
        )

    def test_pitched_roof_mesh_has_slope_and_closed_shell(self):
        hull = [(0.0, 0.0), (6.0, 0.0), (6.0, 10.0), (0.0, 10.0)]

        verts, tris = _gable_roof_mesh(hull, 2.7, 30.0, 0.15)

        self.assertTrue(verts)
        self.assertTrue(tris)
        self.assertAlmostEqual(max(point[2] for point in verts), 3.6)
        self.assertAlmostEqual(min(point[2] for point in verts), 2.55)
        edge_counts = {}
        for triangle in tris:
            for index in range(3):
                edge = tuple(sorted((triangle[index], triangle[(index + 1) % 3])))
                edge_counts[edge] = edge_counts.get(edge, 0) + 1
        self.assertTrue(all(count == 2 for count in edge_counts.values()))

    def test_converts_line_entities_to_wall_segments(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_line(
            (0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"}
        )
        document.modelspace().add_line(
            (0, 120), (5000, 120), dxfattribs={"layer": "A-MUROS"}
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        self.assertEqual(len(records), 1)
        wall = records[0]
        self.assertEqual(wall.category, "Muros")
        self.assertAlmostEqual(max(point[0] for point in wall.verts) - min(point[0] for point in wall.verts), 5.0)
        self.assertAlmostEqual(max(point[1] for point in wall.verts) - min(point[1] for point in wall.verts), 0.12)
        self.assertAlmostEqual(max(point[2] for point in wall.verts) - min(point[2] for point in wall.verts), 3.0)

    def test_mesh_geometry_accepts_numpy_array_vertices(self):
        entity = SimpleNamespace(
            dxftype=lambda: "MESH",
            vertices=numpy.array([
                (0.0, 0.0, 0.0),
                (2.0, 0.0, 0.0),
                (2.0, 1.0, 0.0),
                (0.0, 1.0, 0.0),
            ]),
            faces=[(0, 1, 2, 3)],
        )

        vertices, triangles = geometry_of(
            entity,
            None,
            lambda x, y, z: (x, y, z),
        )

        self.assertEqual(vertices[2], (2.0, 1.0, 0.0))
        self.assertEqual(triangles, [(0, 1, 2), (0, 2, 3)])

    def test_3d_face_entity_converts_and_keeps_source_z(self):
        document = ezdxf.new("R2018")
        document.units = ezdxf.units.M
        entity = document.modelspace().add_3dface(
            [(0, 0, 0), (2, 0, 0), (2, 1, 1), (0, 1, 1)],
            dxfattribs={"layer": "A-MUROS"},
        )

        vertices, triangles = geometry_of(entity, None, lambda x, y, z: (x, y, z))
        storeys = storeys_from_dxf(document, default_storeys())
        records = extract_meshes(document, DEFAULT_RULES, storeys, "m")

        self.assertEqual(vertices[2], (2.0, 1.0, 1.0))
        self.assertEqual(triangles, [(0, 1, 2), (0, 2, 3)])
        self.assertTrue(records)

    def test_merges_edge_connected_3d_faces_and_preserves_source_handles(self):
        document = ezdxf.new("R2018")
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        first = modelspace.add_3dface(
            [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
            dxfattribs={"layer": "A-MUROS"},
        )
        second = modelspace.add_3dface(
            [(1, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0)],
            dxfattribs={"layer": "A-MUROS"},
        )
        separate = modelspace.add_3dface(
            [(4, 0, 0), (5, 0, 0), (5, 1, 0), (4, 1, 0)],
            dxfattribs={"layer": "A-MUROS"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), "m")
        walls = [record for record in records if record.ifc_class == "IfcWall"]
        merged = next(
            record for record in walls
            if record.psets["BIMPro_Source"].get("SourceEntityCount") == 2
        )

        self.assertEqual(len(walls), 2)
        self.assertEqual(len(merged.tris), 4)
        self.assertEqual(
            set(merged.psets["BIMPro_Source"]["SourceEntityHandles"].split(",")),
            {first.dxf.handle, second.dxf.handle},
        )
        self.assertEqual(
            next(record for record in walls if record is not merged).handle,
            separate.dxf.handle,
        )

    def test_ianua_dxf_keeps_three_storeys_and_classifies_pitched_roof(self):
        source = Path(__file__).resolve().parents[2] / "Casa_Ianua_3D.dxf"
        document = ezdxf.readfile(str(source))
        storeys = default_storeys()
        records = extract_meshes(document, DEFAULT_RULES, storeys)

        self.assertEqual(
            [storey.name for storey in storeys],
            ["Planta Baja", "Planta Alta", "Azotea"],
        )
        roofs = [record for record in records if record.ifc_class == "IfcRoof"]
        self.assertEqual(len(roofs), 1)
        self.assertEqual(roofs[0].storey, "Azotea")
        self.assertGreater(
            max(vertex[2] for vertex in roofs[0].verts)
            - min(vertex[2] for vertex in roofs[0].verts),
            1.0,
        )
        self.assertGreater(
            roofs[0].psets["BIMPro_Source"]["SourceEntityCount"],
            1,
        )

    def test_ianua_dxf_preserves_and_cuts_doors_and_windows(self):
        source = Path(__file__).resolve().parents[2] / "Casa_Ianua_3D.dxf"
        document = ezdxf.readfile(str(source))
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), stats=stats,
        )

        self.assertEqual(
            sum(record.ifc_class == "IfcDoor" for record in records),
            10,
        )
        self.assertEqual(
            sum(record.ifc_class == "IfcWindow" for record in records),
            17,
        )
        self.assertEqual(stats["wall_openings_cut_count"], 27)
        self.assertEqual(stats["wall_openings_source_geometry_cut_count"], 1)
        self.assertEqual(stats["wall_openings_unapplied_count"], 0)
        self.assertTrue(any(
            record.ifc_class == "IfcWindow"
            and record.handle == "45E"
            and record.psets["BIMPro_Opening"]["WallCutStatus"]
            == "SOURCE_GEOMETRY_ALREADY_OPEN"
            for record in records
        ))

    def test_polyface_preserves_source_faces_and_negative_elevations(self):
        document = ezdxf.new("R12")
        polyface = document.modelspace().add_polyface(
            dxfattribs={"layer": "A-MUROS"},
        )
        points = [
            (0, 0, -2), (2, 0, -2), (2, 1, -2), (0, 1, -2),
            (0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0),
        ]
        face_indices = [
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        ]
        polyface.append_faces([
            [points[index] for index in face]
            for face in face_indices
        ])

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), unit_override="m",
        )
        wall = next(record for record in records if record.ifc_class == "IfcWall")

        self.assertEqual(len(wall.verts), 8)
        self.assertEqual(len(wall.tris), 12)
        self.assertEqual(min(point[2] for point in wall.verts), -2.0)
        self.assertEqual(max(point[2] for point in wall.verts), 0.0)
        self.assertEqual(
            wall.psets["BIMPro_Source"]["GeometryStatus"],
            "SOURCE_POLYFACE_MESH",
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "polyface-r12.ifc"
            build_ifc(
                records, default_storeys(), "Polyface R12", "Test", "Test",
                str(output), twin=False,
            )
            model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)
        self.assertEqual(logger.statements, [])
        self.assertEqual(len(model.by_type("IfcWall")), 1)

    def test_arq_placas_polyface_becomes_floor_slab(self):
        document = ezdxf.new("R12")
        polyface = document.modelspace().add_polyface(
            dxfattribs={"layer": "ARQ_PLACAS"},
        )
        points = [
            (0, 0, 0), (2, 0, 0), (2, 3, 0), (0, 3, 0),
            (0, 0, 0.15), (2, 0, 0.15), (2, 3, 0.15), (0, 3, 0.15),
        ]
        face_indices = [
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        ]
        polyface.append_faces([
            [points[index] for index in face]
            for face in face_indices
        ])

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), unit_override="m",
        )
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].ifc_class, "IfcSlab")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "arq-placas.ifc"
            build_ifc(
                records, default_storeys(), "Placas arquitectónicas",
                "Test", "Test", str(output), twin=False,
            )
            model = ifcopenshell.open(str(output))

        slabs = model.by_type("IfcSlab")
        self.assertEqual(len(slabs), 1)
        self.assertEqual(slabs[0].PredefinedType, "FLOOR")

    def test_preserves_polyface_window_in_a_source_gap_between_wall_segments(self):
        document = ezdxf.new("R12")
        modelspace = document.modelspace()
        face_indices = [
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        ]

        def add_box(layer, x0, x1, y0, y1, z0, z1):
            points = [
                (x0, y0, z0), (x1, y0, z0),
                (x1, y1, z0), (x0, y1, z0),
                (x0, y0, z1), (x1, y0, z1),
                (x1, y1, z1), (x0, y1, z1),
            ]
            polyface = modelspace.add_polyface(dxfattribs={"layer": layer})
            polyface.append_faces([
                [points[index] for index in face]
                for face in face_indices
            ])
            return polyface

        add_box("A-MUROS", 0, 2, 0, 0.12, 2.95, 5.45)
        add_box("A-MUROS", 3, 5, 0, 0.12, 2.95, 5.45)
        add_box("A-MUROS", 2, 3, 0, 0.12, 2.95, 4.45)
        add_box("A-MUROS", 2, 3, 0, 0.12, 5.05, 5.45)
        add_box("A-VENTANAS", 2, 3, 0.04, 0.08, 4.45, 5.05)
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), "m", stats,
        )

        window = next(record for record in records if record.ifc_class == "IfcWindow")
        self.assertEqual(window.psets["BIMPro_Source"]["GeometryStatus"], "SOURCE_POLYFACE_MESH")
        self.assertNotIn("BIMPro_Window", window.psets)
        self.assertAlmostEqual(min(point[2] for point in window.verts), 4.45)
        self.assertAlmostEqual(max(point[2] for point in window.verts), 5.05)
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallCutStatus"],
            "SOURCE_GEOMETRY_ALREADY_OPEN",
        )
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallAssociationStatus"],
            "SOURCE_GEOMETRY_SEGMENTED",
        )
        self.assertNotIn("WallHandle", window.psets["BIMPro_Opening"])
        self.assertEqual(stats["wall_openings_source_geometry_cut_count"], 1)
        self.assertEqual(stats["wall_openings_unapplied_count"], 0)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "segmented-window.ifc"
            build_ifc(
                records, default_storeys(), "Segmented window", "Test", "Test",
                str(output), twin=False,
            )
            model = ifcopenshell.open(str(output))
            self.assertEqual(len(model.by_type("IfcWindow")), 1)
            self.assertEqual(len(model.by_type("IfcOpeningElement")), 0)

    def test_legacy_polygon_mesh_and_closed_3d_polyline_keep_source_surfaces(self):
        document = ezdxf.new("R12")
        modelspace = document.modelspace()
        polygon_mesh = modelspace.add_polymesh(
            (2, 2), dxfattribs={"layer": "A-MUROS"},
        )
        for position, point in (
            ((0, 0), (0, 0, -2)),
            ((0, 1), (2, 0, -2)),
            ((1, 0), (0, 1, -2)),
            ((1, 1), (2, 1, -2)),
        ):
            polygon_mesh.set_mesh_vertex(position, point)
        closed_polyline = modelspace.add_polyline3d(
            [(3, 0, -2), (5, 0, -2), (5, 1, -2), (3, 1, -2)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        rule = match_rule("A-MUROS", DEFAULT_RULES)
        identity = lambda x, y, z: (x, y, z)

        mesh_vertices, mesh_triangles = geometry_of(polygon_mesh, rule, identity)
        loop_vertices, loop_triangles = geometry_of(closed_polyline, rule, identity)

        self.assertEqual(len(mesh_vertices), 4)
        self.assertEqual(len(mesh_triangles), 2)
        self.assertTrue(all(point[2] == -2 for point in mesh_vertices))
        self.assertEqual(len(loop_vertices), 4)
        self.assertEqual(len(loop_triangles), 2)
        self.assertTrue(all(point[2] == -2 for point in loop_vertices))

    def test_3d_polyline_sweeps_beam_in_source_space_and_classifies_foundation(self):
        document = ezdxf.new("R12")
        document.modelspace().add_polyline3d(
            [(100, 200, -3), (104, 200, -2)],
            dxfattribs={"layer": "VIGA DE CIMENTACIÓN"},
        )

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), unit_override="m",
        )
        beam = next(record for record in records if record.ifc_class == "IfcBeam")

        self.assertEqual(beam.category, "Vigas de cimentación")
        self.assertLess(min(point[0] for point in beam.verts), 100.0)
        self.assertGreater(max(point[0] for point in beam.verts), 104.0)
        self.assertLess(min(point[2] for point in beam.verts), -3.0)
        self.assertGreater(max(point[2] for point in beam.verts), -2.0)
        self.assertEqual(
            beam.psets["BIMPro_Source"]["GeometryStatus"],
            "INFERRED_3D_POLYLINE_SWEEP_REQUIRES_REVIEW",
        )
        self.assertEqual(
            match_rule("ZAPATAS", DEFAULT_RULES).ifc_class,
            "IfcFooting",
        )

    def test_r12_polylines_infer_openings_and_unrecognized_door_lines_are_excluded(self):
        document = ezdxf.new("R12")
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (5, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0, 0.12), (5, 0.12), dxfattribs={"layer": "A-MUROS"})
        window_outline = modelspace.add_polyline2d(
            [(2, 0), (3, 0), (3, 0.08), (2, 0.08)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        door_outline = modelspace.add_polyline2d(
            [(3.5, 0), (4.4, 0), (4.4, 0.08), (3.5, 0.08)],
            close=True,
            dxfattribs={"layer": "A-PUERTAS"},
        )
        stray_door_line = modelspace.add_line(
            (7, 0), (7.9, 0), dxfattribs={"layer": "A-PUERTA-UNKNOWN"},
        )
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), unit_override="m",
            stats=stats,
        )

        windows = [record for record in records if record.ifc_class == "IfcWindow"]
        doors = [record for record in records if record.ifc_class == "IfcDoor"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(doors), 1)
        self.assertEqual(stats["wall_openings_cut_count"], 2)
        self.assertNotIn(str(stray_door_line.dxf.handle), {
            record.handle for record in records
        })
        self.assertIn(
            "UNRECOGNIZED_2D_DOOR_WINDOW_SYMBOL",
            stats["excluded_entity_reason_counts"],
        )
        self.assertIn(
            str(window_outline.dxf.handle),
            windows[0].psets["BIMPro_Window"]["SourceEntityHandles"],
        )
        self.assertIn(
            str(door_outline.dxf.handle),
            doors[0].psets["BIMPro_Opening"]["SourceEntityHandles"],
        )

    def test_viewer_recenters_large_dxf_coordinates_without_clipping(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((1000, 200), (1100, 200), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((1000, 200.12), (1100, 200.12), dxfattribs={"layer": "A-MUROS"})
        storeys = default_storeys()
        records = extract_meshes(document, DEFAULT_RULES, storeys)

        geometry, metadata = build_viewer_payload(records, storeys, [], "Large coordinates")
        encoded = base64.b64decode(geometry[0][5])
        quantized = struct.unpack("<" + "h" * (len(encoded) // 2), encoded)
        decoded_x = [
            quantized[index] / metadata["coordinate_scale"]
            for index in range(0, len(quantized), 3)
        ]

        self.assertAlmostEqual(metadata["coordinate_origin"][0], 1050.0)
        self.assertLess(metadata["coordinate_scale"], 1000.0)
        self.assertAlmostEqual(max(decoded_x) - min(decoded_x), 100.0, places=2)
        self.assertLessEqual(max(abs(value) for value in quantized), 32767)

    def test_explicit_metre_override_takes_precedence_over_dxf_header(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_line(
            (0, 0), (12, 0), dxfattribs={"layer": "A-MUROS"}
        )
        document.modelspace().add_line(
            (0, 0.12), (12, 0.12), dxfattribs={"layer": "A-MUROS"}
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), "m")

        wall = records[0]
        self.assertAlmostEqual(max(point[0] for point in wall.verts) - min(point[0] for point in wall.verts), 12.0)
        self.assertEqual(wall.psets["BIMPro_Source"]["UnitOverride"], "m")
        self.assertEqual(wall.psets["BIMPro_Source"]["UnitScaleToMeters"], 1.0)

    def test_inherits_insert_layer_and_does_not_treat_layer_zero_as_walls(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        block = document.blocks.new("LINEWORK")
        block.add_line((0, 0), (5000, 0), dxfattribs={"layer": "0"})
        modelspace = document.modelspace()
        modelspace.add_blockref("LINEWORK", (0, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_blockref("LINEWORK", (10000, 0), dxfattribs={"layer": "A-SIMB EJES"})
        modelspace.add_line((20000, 0), (25000, 0), dxfattribs={"layer": "0"})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        self.assertEqual(len(records), 1)
        inherited_wall = next(record for record in records if record.category == "Muros")
        self.assertEqual(inherited_wall.psets["BIMPro_Source"]["CapaDXF"], "A-MUROS")
        self.assertEqual(inherited_wall.psets["BIMPro_Source"]["CapaDXFOriginal"], "0")
        self.assertGreaterEqual(stats["excluded_entity_reason_counts"]["NO_SEMANTIC_CLASSIFICATION"], 1)

    def test_applies_insert_rotation_and_scale_only_once(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        block = document.blocks.new("TRANSFORMED_LINE")
        block.add_line((0, 0), (1, 0), dxfattribs={"layer": "0"})
        document.modelspace().add_blockref(
            "TRANSFORMED_LINE",
            (10, 5),
            dxfattribs={"layer": "A-MUROS", "xscale": 2, "yscale": 2, "rotation": 90},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), "m")

        self.assertEqual(len(records), 1)
        wall = records[0]
        self.assertAlmostEqual(min(point[0] for point in wall.verts), 9.94)
        self.assertAlmostEqual(max(point[0] for point in wall.verts), 10.06)
        self.assertAlmostEqual(min(point[1] for point in wall.verts), 5.0)
        self.assertAlmostEqual(max(point[1] for point in wall.verts), 7.0)

    def test_scales_millimetre_geometry_to_ifc_metres(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_lwpolyline(
            [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        wall = next(record for record in records if record.category == "Muros")
        for axis, expected in enumerate((5.0, 4.0, 2.7)):
            extent = max(point[axis] for point in wall.verts) - min(point[axis] for point in wall.verts)
            self.assertAlmostEqual(extent, expected, places=6)

    def test_metre_sized_plan_declared_as_millimetres_is_not_rejected(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_lwpolyline(
            [(0, 0), (5, 0), (5, 4), (0, 4)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())
        self.assertTrue(records)

    def test_assigns_and_aligns_explicit_side_by_side_floor_plans(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2500, 5000), "layer": "A-TEXTOS"})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (17500, 5000), "layer": "A-TEXTOS"})
        modelspace.add_lwpolyline(
            [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        modelspace.add_lwpolyline(
            [(15000, 0), (20000, 0), (20000, 4000), (15000, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        modelspace.add_lwpolyline(
            [(500, 500), (4500, 500), (4500, 3500), (500, 3500)],
            close=True,
            dxfattribs={"layer": "A-ESPACIO"},
        )
        modelspace.add_lwpolyline(
            [(15500, 500), (19500, 500), (19500, 3500), (15500, 3500)],
            close=True,
            dxfattribs={"layer": "A-ESPACIO"},
        )

        storeys = default_storeys()
        stats = {}
        default_records = extract_meshes(document, DEFAULT_RULES, storeys)
        self.assertFalse(any(record.category == "Cubiertas" for record in default_records))
        records = extract_meshes(document, DEFAULT_RULES, storeys, stats=stats, roof_configuration="pitched")
        walls = [record for record in records if record.category == "Muros"]
        ground = next(record for record in walls if record.storey == "Planta Baja")
        upper = next(record for record in walls if record.storey == "Planta Alta")
        roofs = [record for record in records if record.category == "Cubiertas"]

        self.assertEqual(len(walls), 2)
        self.assertEqual(len(roofs), 1)
        self.assertEqual(roofs[0].ifc_class, "IfcRoof")
        self.assertEqual(roofs[0].psets["BIMPro_Roof"]["GeometryStatus"], "SUPUESTO")
        self.assertEqual(roofs[0].psets["BIMPro_Roof"]["RoofType"], "PITCHED_GABLE")
        self.assertEqual(roofs[0].psets["BIMPro_Roof"]["PitchPercent"], 30.0)
        self.assertEqual(roofs[0].psets["BIMPro_Roof"]["MaterialSpecification"], "NOT_SPECIFIED")
        self.assertEqual(roofs[0].psets["BIMPro_Roof"]["ConstructionUse"], "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING")
        self.assertTrue(stats["inferred_roof"]["generated"])
        self.assertEqual(stats["inferred_roof"]["status"], "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING")
        self.assertEqual(upper.elev, 3.0)
        for axis in (0, 1):
            self.assertAlmostEqual(min(point[axis] for point in ground.verts), min(point[axis] for point in upper.verts))
            self.assertAlmostEqual(max(point[axis] for point in ground.verts), max(point[axis] for point in upper.verts))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "two-storey.ifc"
            build_ifc(
                records, storeys, "Test", "Tester", "Test Lab", str(output),
                twin=True,
            )
            model = ifcopenshell.open(str(output))

        self.assertEqual(len(model.by_type("IfcBuilding")), 1)
        self.assertEqual(
            [storey.Name for storey in model.by_type("IfcBuildingStorey")],
            ["Planta Baja", "Planta Alta"],
        )
        self.assertEqual(len(model.by_type("IfcRoof")), 1)
        _, viewer_meta = build_viewer_payload(records, storeys, [], "Test")
        self.assertEqual(
            [storey["name"] for storey in viewer_meta["storeys"]],
            ["Planta Baja", "Planta Alta"],
        )

        slab_stats = {}
        slab_records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys,
            stats=slab_stats,
            roof_configuration="residential-slabs-015",
        )
        slabs = [record for record in slab_records if record.ifc_class == "IfcSlab"]
        self.assertEqual(len(slabs), 3)
        self.assertEqual([record.category for record in slabs], ["Losas", "Losas", "Cubiertas"])
        self.assertEqual(slabs[0].name, "Firme PB (provisional)")
        self.assertEqual(slab_stats["inferred_ground_floor_slab"]["generated"], 1)
        self.assertFalse(any(record.ifc_class == "IfcRoof" for record in slab_records))
        self.assertEqual(slab_stats["inferred_interfloor_slabs"]["generated"], 1)
        self.assertTrue(slab_stats["inferred_roof"]["generated"])
        self.assertGreater(slab_stats["inferred_roof"]["footprint_area_m2"], 0)
        json.dumps(slab_stats, allow_nan=False)
        for slab in slabs:
            construction = slab.psets["BIMPro_Construction"]
            self.assertEqual(construction["Thickness_m"], 0.15)
            self.assertGreater(construction["FootprintArea_m2"], 0)
            self.assertEqual(construction["CostStatus"], "PENDING_BUDGET_AND_MARKET_REFERENCE")
            self.assertEqual(
                construction["ConstructionUse"],
                "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING",
            )
            z_values = [point[2] for point in slab.verts]
            self.assertAlmostEqual(max(z_values) - min(z_values), 0.15)
            edge_counts = {}
            for triangle in slab.tris:
                for index in range(3):
                    edge = tuple(sorted((triangle[index], triangle[(index + 1) % 3])))
                    edge_counts[edge] = edge_counts.get(edge, 0) + 1
            self.assertTrue(all(count == 2 for count in edge_counts.values()))
        combined_stats = {}
        combined_records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys,
            stats=combined_stats,
            roof_configuration="residential-slabs-015-pitched",
        )
        self.assertEqual(
            sum(record.ifc_class == "IfcSlab" for record in combined_records),
            2,
        )
        self.assertEqual(
            sum(record.ifc_class == "IfcRoof" for record in combined_records),
            1,
        )
        self.assertEqual(combined_stats["inferred_interfloor_slabs"]["generated"], 1)
        self.assertEqual(combined_stats["inferred_roof"]["profile"], "PITCHED_GABLE")
        takeoff = build_takeoff(slab_records)
        slab_items = [
            item for item in takeoff["items"]
            if item["ifc_class"] == "IfcSlab"
            and item["construction"] is not None
        ]
        self.assertEqual(len(slab_items), 3)
        self.assertTrue(all(item["material"]["unit_cost"] is None for item in slab_items))
        self.assertTrue(all(item["quantities"]["volume_m3"] is not None for item in slab_items))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "residential-slabs.ifc"
            build_ifc(slab_records, storeys, "Test", "Tester", "Test Lab", str(output))
            slab_model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)
        self.assertEqual(len(slab_model.by_type("IfcSlab")), 3)
        self.assertEqual(len(slab_model.by_type("IfcRoof")), 0)
        slab_predefined_types = {
            slab.PredefinedType for slab in slab_model.by_type("IfcSlab")
        }
        self.assertIn("ROOF", slab_predefined_types)
        self.assertIn("FLOOR", slab_predefined_types)
        self.assertEqual(logger.statements, [])
        for slab in slab_model.by_type("IfcSlab"):
            pset_names = [
                relation.RelatingPropertyDefinition.Name
                for relation in slab.IsDefinedBy
                if relation.is_a("IfcRelDefinesByProperties")
            ]
            self.assertIn("Pset_BIMPro_Construction", pset_names)
        _, slab_meta = build_viewer_payload(slab_records, storeys, [], "Test")
        self.assertEqual(slab_meta["takeoff"]["status"], "PRELIMINARY_GEOMETRY_ONLY")
        roof_psets = [
            relation.RelatingPropertyDefinition.Name
            for relation in model.by_type("IfcRoof")[0].IsDefinedBy
            if relation.is_a("IfcRelDefinesByProperties")
        ]
        self.assertIn("Pset_BIMPro_Roof", roof_psets)
        upper_storey = next(storey for storey in model.by_type("IfcBuildingStorey") if storey.Name == "Planta Alta")
        upper_elements = [element for relation in upper_storey.ContainsElements for element in relation.RelatedElements]
        self.assertTrue(any(element.is_a("IfcWall") for element in upper_elements))
        upper_sensors = [
            sensor for sensor in model.by_type("IfcSensor")
            if sensor.ObjectPlacement.PlacementRelTo == upper_storey.ObjectPlacement
        ]
        self.assertEqual(len(upper_sensors), 3)
        sensor_source = ifcopenshell.util.element.get_psets(
            upper_sensors[0],
        )["Pset_BIMPro_Source"]
        self.assertEqual(sensor_source["Origin"], "GENERATED")
        self.assertEqual(
            sensor_source["GeometryStatus"],
            "SENSOR_NOT_PRESENT_IN_SOURCE_DXF",
        )
        self.assertTrue(all(sensor.ObjectPlacement.RelativePlacement.Location.Coordinates[2] == 2.4 for sensor in upper_sensors))

    def test_excludes_unlabelled_second_wall_cluster_and_reports_removed_elements(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2500, 5000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (17500, 5000)})

        add_rectangle_wall_pairs(modelspace, 0, 0, 5000, 4000)
        add_rectangle_wall_pairs(modelspace, 15000, 0, 5000, 4000)
        add_rectangle_wall_pairs(modelspace, 30000, 0, 5000, 4000)
        modelspace.add_line((1000, 2000), (1300, 2200), dxfattribs={"layer": "A-JARDINERIA"})
        modelspace.add_lwpolyline(
            [(31000, 1000), (31500, 1000), (31500, 1500), (31000, 1500)],
            close=True,
            dxfattribs={"layer": "A-MOBILIARIO"},
        )
        modelspace.add_line((32000, 1000), (32500, 1000), dxfattribs={"layer": "A-PUERTASVENTANAS"})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        upper_walls = [record for record in records if record.category == "Muros" and record.storey == "Planta Alta"]
        self.assertEqual(len(upper_walls), 4)
        self.assertTrue(all(max(point[0] for point in record.verts) <= 5.2 for record in upper_walls))
        self.assertFalse(any(record.category in {"Mobiliario", "Ventanas"} for record in records))
        self.assertEqual(stats["unlabelled_geometry_excluded"], 5)
        self.assertEqual(stats["excluded_entity_reason_counts"]["MIXED_LAYER_CLASSIFICATION"], 1)
        self.assertGreaterEqual(stats["excluded_entity_reason_counts"]["NO_SEMANTIC_CLASSIFICATION"], 1)

    def test_excludes_detached_furniture_and_windows_outside_marked_building(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2500, 5000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (17500, 5000)})
        modelspace.add_lwpolyline(
            [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        modelspace.add_lwpolyline(
            [(15000, 0), (20000, 0), (20000, 4000), (15000, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )
        modelspace.add_lwpolyline(
            [(500, 500), (1000, 500), (1000, 1000), (500, 1000)],
            close=True,
            dxfattribs={"layer": "A-MOBILIARIO"},
        )
        modelspace.add_lwpolyline(
            [(30000, 500), (30500, 500), (30500, 1000), (30000, 1000)],
            close=True,
            dxfattribs={"layer": "A-MOBILIARIO"},
        )
        modelspace.add_lwpolyline(
            [(31000, 500), (31500, 500), (31500, 1000), (31000, 1000)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        oversized_block = document.blocks.new("mueble fuera de escala")
        oversized_block.add_line((-10000, 0), (10000, 0), dxfattribs={"layer": "0"})
        modelspace.add_blockref(
            "mueble fuera de escala", (2500, 1000), dxfattribs={"layer": "A-MOBILIARIO"},
        )
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        furniture = [record for record in records if record.category == "Mobiliario"]
        windows = [record for record in records if record.category == "Ventanas"]
        self.assertEqual(len(furniture), 1)
        self.assertEqual(len(windows), 0)
        self.assertEqual(stats["geometry_outside_building_excluded"], 3)
        self.assertEqual(stats["detached_ancillary_count"], 0)

    def test_excludes_windows_not_associated_with_walls(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2500, 5000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (17500, 5000)})

        add_rectangle_wall_pairs(modelspace, 0, 0, 5000, 4000)
        add_rectangle_wall_pairs(modelspace, 15000, 0, 5000, 4000)
        modelspace.add_lwpolyline(
            [(0, 1500), (100, 1500), (100, 2400), (0, 2400)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        modelspace.add_lwpolyline(
            [(2000, 1500), (3000, 1500), (3000, 2400), (2000, 2400)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        windows = [record for record in records if record.category == "Ventanas"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(stats["unattached_windows_excluded"], 1)
        self.assertEqual(stats["wall_openings_detected_count"], 2)
        self.assertTrue(stats["unattached_windows_excluded_records"][0]["handle"])
        self.assertEqual(
            stats["unattached_windows_excluded_records"][0]["reason"],
            "WINDOW_NOT_ATTACHED_TO_WALL",
        )

    def test_merges_window_geometry_from_each_insert(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        block = document.blocks.new("puerta 0.90")
        block.add_lwpolyline(
            [(0, 0), (900, 0), (900, 80), (0, 80)],
            close=True,
            dxfattribs={"layer": "0"},
        )
        block.add_line((0, 0), (900, 0), dxfattribs={"layer": "0"})
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2500, 5000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (17500, 5000)})
        for x in (0, 15000):
            add_rectangle_wall_pairs(modelspace, x, 0, 5000, 4000)
        insert = modelspace.add_blockref(
            "puerta 0.90", (1050, 20), dxfattribs={"layer": "A-PUERTASVENTANAS"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        doors = [record for record in records if record.category == "Puertas"]
        self.assertEqual(len(doors), 1)
        self.assertEqual(doors[0].handle, insert.dxf.handle)
        self.assertEqual(doors[0].psets["BIMPro_Source"]["BloqueDXF"], "puerta 0.90")
        self.assertEqual(
            doors[0].psets["BIMPro_Source"]["ClassificationStatus"],
            "INFERRED_REQUIRES_REVIEW",
        )
        self.assertGreater(len(doors[0].tris), 2)

    def test_infers_window_panels_from_repeated_geometry_on_mixed_layer(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        layer = "A-PUERTASVENTANAS"
        block = document.blocks.new("puerta 0.90")
        block.add_line((0, 0), (0.9, 0))
        document.modelspace().add_blockref(
            "puerta 0.90", (0, 0), dxfattribs={"layer": layer},
        )

        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (0, 0)})
        modelspace.add_line((-0.5, -0.06), (1.5, -0.06), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((-0.5, 0.06), (1.5, 0.06), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((2.015, 0.0), (2.015, 3.0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((2.135, 0.0), (2.135, 3.0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(2.0, 1.0), (2.05, 1.0), (2.05, 1.9), (2.0, 1.9)],
            close=True,
            dxfattribs={"layer": layer},
        )
        modelspace.add_lwpolyline(
            [(2.1, 1.0), (2.15, 1.0), (2.15, 1.9), (2.1, 1.9)],
            close=True,
            dxfattribs={"layer": layer},
        )
        for x in (2.0, 2.05, 2.1, 2.15, 2.075):
            modelspace.add_line((x, 1.0), (x, 1.9), dxfattribs={"layer": layer})
        modelspace.add_lwpolyline(
            [(10.0, 1.0), (10.05, 1.0), (10.05, 2.6), (10.0, 2.6)],
            close=True,
            dxfattribs={"layer": layer},
        )
        modelspace.add_lwpolyline(
            [(10.1, 1.0), (10.15, 1.0), (10.15, 2.6), (10.1, 2.6)],
            close=True,
            dxfattribs={"layer": layer},
        )
        for x in (10.0, 10.05, 10.1, 10.15, 10.075):
            modelspace.add_line((x, 1.0), (x, 2.6), dxfattribs={"layer": layer})
        modelspace.add_line((5.0, 0.0), (6.0, 0.0), dxfattribs={"layer": layer})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        windows = [record for record in records if record.ifc_class == "IfcWindow"]
        doors = [record for record in records if record.ifc_class == "IfcDoor"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(len(doors), 1)
        window = windows[0]
        self.assertEqual(
            window.psets["BIMPro_Source"]["ClassificationStatus"],
            "INFERRED_REQUIRES_REVIEW",
        )
        self.assertIn(
            "MIXED_LAYER_WINDOW_SYMBOL:entities=7",
            window.psets["BIMPro_Source"]["ClassificationEvidence"],
        )
        self.assertEqual(window.psets["BIMPro_Window"]["WallGap_m"], 0.05)
        self.assertEqual(window.psets["BIMPro_Window"]["Width_m"], 0.9)
        self.assertEqual(window.psets["BIMPro_Window"]["SillHeight_m"], 0.9)
        self.assertEqual(window.psets["BIMPro_Window"]["Height_m"], 1.2)
        self.assertEqual(len(window.psets["BIMPro_Window"]["SourceEntityHandles"].split(",")), 7)
        self.assertEqual(stats["inferred_window_symbol_count"], 1)
        self.assertEqual(stats["inferred_window_cut_count"], 1)
        self.assertEqual(stats["wall_openings_cut_count"], 2)
        self.assertEqual(stats["inferred_window_source_entity_count"], 7)
        self.assertEqual(stats["excluded_entity_reason_counts"]["MIXED_LAYER_CLASSIFICATION"], 8)
        self.assertEqual(min(point[2] for point in window.verts), 0.9)
        self.assertEqual(max(point[2] for point in window.verts), 2.1)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "mixed-layer-windows.ifc"
            build_ifc(records, default_storeys(), "Mixed layer windows", "Test", "Test", str(output), twin=False)
            model = ifcopenshell.open(str(output))
        self.assertEqual(len(model.by_type("IfcWindow")), 1)

    def test_groups_separate_layer_window_outline_and_glazing_line(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((0.0, 0.05), (5.0, 0.05), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0.0, 0.17), (5.0, 0.17), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(2.0, 0.0), (3.0, 0.0), (3.0, 0.2), (2.0, 0.2)],
            close=True,
            dxfattribs={"layer": "A-VENTANA"},
        )
        modelspace.add_line((2.0, 0.1), (3.0, 0.1), dxfattribs={"layer": "A-VENTANA"})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        windows = [record for record in records if record.ifc_class == "IfcWindow"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0].psets["BIMPro_Window"]["Width_m"], 1.0)
        self.assertEqual(
            windows[0].psets["BIMPro_Source"]["GeometryStatus"],
            "INFERRED_GLAZING_PANEL_FROM_2D_SYMBOL",
        )
        self.assertEqual(len(windows[0].psets["BIMPro_Window"]["SourceEntityHandles"].split(",")), 2)

    def test_groups_hinged_and_sliding_door_2d_symbols(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        layer = "A-PUERTA"

        modelspace.add_line((0.0, -0.1), (0.0, 0.1), dxfattribs={"layer": layer})
        modelspace.add_line((1.0, -0.1), (1.0, 0.1), dxfattribs={"layer": layer})
        modelspace.add_line((0.0, 0.0), (0.0, 1.0), dxfattribs={"layer": layer})
        modelspace.add_arc((0.0, 0.0), 1.0, 0.0, 90.0, dxfattribs={"layer": layer})

        modelspace.add_line((2.0, 0.9), (2.0, 1.1), dxfattribs={"layer": layer})
        modelspace.add_line((3.6, 0.9), (3.6, 1.1), dxfattribs={"layer": layer})
        modelspace.add_line((2.05, 0.96), (3.35, 0.96), dxfattribs={"layer": layer})
        modelspace.add_line((2.25, 1.04), (3.55, 1.04), dxfattribs={"layer": layer})
        modelspace.add_line((-0.5, -0.06), (1.5, -0.06), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((-0.5, 0.06), (1.5, 0.06), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((1.5, 0.94), (4.1, 0.94), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((1.5, 1.06), (4.1, 1.06), dxfattribs={"layer": "A-MUROS"})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        doors = [record for record in records if record.ifc_class == "IfcDoor"]
        self.assertEqual(len(doors), 2)
        self.assertEqual(
            sorted(record.psets["BIMPro_Opening"]["Width_m"] for record in doors),
            [1.0, 1.6],
        )
        self.assertTrue(all(
            record.psets["BIMPro_Source"]["GeometryStatus"]
            == "INFERRED_DOOR_PANEL_FROM_2D_SYMBOL"
            for record in doors
        ))
        self.assertTrue(all(
            len(record.psets["BIMPro_Opening"]["SourceEntityHandles"].split(",")) == 4
            for record in doors
        ))
        self.assertEqual(stats["inferred_door_symbol_count"], 2)
        self.assertEqual(stats["inferred_door_source_entity_count"], 8)

    def test_recognizes_hinged_door_on_mixed_layer_and_cuts_wall(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (5, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0, 0.12), (5, 0.12), dxfattribs={"layer": "A-MUROS"})
        mixed_layer = "A-PUERTASVENTANAS"
        modelspace.add_line((1.5, -0.04), (1.5, 0.16), dxfattribs={"layer": mixed_layer})
        modelspace.add_line((2.4, -0.04), (2.4, 0.16), dxfattribs={"layer": mixed_layer})
        modelspace.add_arc(
            (1.5, 0.06), 0.9, 0, 90, dxfattribs={"layer": mixed_layer},
        )
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        doors = [record for record in records if record.ifc_class == "IfcDoor"]
        walls = [record for record in records if record.ifc_class == "IfcWall"]
        self.assertEqual(len(doors), 1)
        self.assertEqual(
            doors[0].psets["BIMPro_Source"]["ClassificationStatus"],
            "INFERRED_REQUIRES_REVIEW",
        )
        self.assertEqual(doors[0].psets["BIMPro_Opening"]["WallCutStatus"], "SEGMENTED")
        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertFalse(any(
            min(point[0] for point in wall.verts) <= 1.95 <= max(point[0] for point in wall.verts)
            and min(point[2] for point in wall.verts) <= 1.0 <= max(point[2] for point in wall.verts)
            for wall in walls
        ))

    def test_associates_opening_with_wall_when_storey_labels_differ(self):
        records = make_opening_wall_records(window_center_y=0.20)
        opening = next(record for record in records if record.ifc_class == "IfcWindow")
        records = [
            replace(record, storey="Planta Alta", elev=3.0)
            if record is opening else record
            for record in records
        ]
        stats = {}

        result = _segment_walls_for_openings(records, stats)
        associated = next(record for record in result if record.ifc_class == "IfcWindow")

        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(
            associated.psets["BIMPro_Opening"]["WallAssociationStatus"],
            "CORRECTED_NEAREST_WALL",
        )
        self.assertEqual(
            associated.psets["BIMPro_Opening"]["WallCutStatus"],
            "SEGMENTED",
        )

    def test_pairs_parallel_2d_wall_lines_into_measured_wall(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (5, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0, 0.2), (5, 0.2), dxfattribs={"layer": "A-MUROS"})
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), "m", stats,
        )

        walls = [record for record in records if record.ifc_class == "IfcWall"]
        self.assertEqual(len(walls), 1)
        self.assertAlmostEqual(
            walls[0].psets["BIMPro_Wall"]["Thickness_m"],
            0.2,
        )
        self.assertAlmostEqual(
            walls[0].psets["BIMPro_Wall"]["CenterlineLength_m"],
            5.0,
        )
        self.assertEqual(stats["paired_2d_wall_count"], 1)
        self.assertEqual(stats["unpaired_2d_wall_lines"], [])

    def test_excludes_unpaired_2d_wall_line_with_review_reason(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        document.modelspace().add_line(
            (0, 0), (5, 0), dxfattribs={"layer": "A-MUROS"},
        )
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), "m", stats,
        )

        self.assertFalse(any(record.ifc_class == "IfcWall" for record in records))
        self.assertEqual(len(stats["unpaired_2d_wall_lines"]), 1)
        self.assertEqual(
            stats["excluded_entity_reason_counts"]["UNPAIRED_2D_WALL_LINE"],
            1,
        )

    def test_unpaired_closed_2d_wall_lines_are_excluded_and_openings_remain_pending(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (0.5, 4.3)})
        corners = [(0, 0), (6, 0), (6, 4), (0, 4)]
        for index, start in enumerate(corners):
            modelspace.add_line(
                start,
                corners[(index + 1) % len(corners)],
                dxfattribs={"layer": "A-MUROS"},
            )
        modelspace.add_line((3, 0), (3, 4), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(1.5, 0), (2.5, 0), (2.5, 0.08), (1.5, 0.08)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        modelspace.add_lwpolyline(
            [(4.0, 0), (4.9, 0), (4.9, 0.08), (4.0, 0.08)],
            close=True,
            dxfattribs={"layer": "A-PUERTAS"},
        )
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), stats=stats,
        )

        self.assertEqual(stats["assumed_2d_wall_count"], 0)
        self.assertEqual(stats["paired_2d_wall_count"], 0)
        self.assertEqual(stats["wall_openings_cut_count"], 0)
        pending_openings = (
            stats["wall_openings_unapplied"]
            + stats["unattached_windows_excluded_records"]
        )
        self.assertEqual(len(pending_openings), 2)
        self.assertFalse(any(record.ifc_class == "IfcWall" for record in records))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "closed-2d-plan.ifc"
            build_ifc(
                records,
                storeys_from_dxf(document, default_storeys()),
                "Closed 2D plan",
                "Test",
                "Test",
                str(output),
                twin=False,
            )
            model = ifcopenshell.open(str(output))
        self.assertEqual(len(model.by_type("IfcOpeningElement")), 0)
        self.assertEqual(len(model.by_type("IfcRelVoidsElement")), 0)
        self.assertEqual(len(model.by_type("IfcRelFillsElement")), 0)

    def test_unpaired_shared_wall_edges_are_not_assumed_to_be_walls(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        rooms = [
            [(0, 0), (3, 0), (3, 4), (0, 4)],
            [(3, 0), (6, 0), (6, 4), (3, 4)],
        ]
        for corners in rooms:
            for index, start in enumerate(corners):
                modelspace.add_line(
                    start,
                    corners[(index + 1) % len(corners)],
                    dxfattribs={"layer": "A-MUROS"},
                )
        stats = {}

        records = extract_meshes(
            document, DEFAULT_RULES, default_storeys(), "m", stats,
        )

        walls = [record for record in records if record.ifc_class == "IfcWall"]
        self.assertEqual(stats["assumed_2d_wall_count"], 0)
        self.assertEqual(stats["paired_2d_wall_count"], 0)
        self.assertEqual(len(walls), 0)
        self.assertGreater(len(stats["unpaired_2d_wall_lines"]), 0)

    def test_generates_interfloor_slab_for_level_layer_walls_without_plan_markers(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for level in (1, 2):
            layer = f"A-MUROS-PISO{level}"
            add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12, layer)
        modelspace.add_line(
            (1, 1),
            (4, 1),
            dxfattribs={"layer": "A-MUROS-PISO2"},
        )
        modelspace.add_line(
            (1, 1.12),
            (4, 1.12),
            dxfattribs={"layer": "A-MUROS-PISO2"},
        )
        storeys = storeys_from_dxf(document, default_storeys())
        stats = {}

        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys,
            unit_override="m",
            stats=stats,
            roof_configuration="residential-slabs-015",
        )

        slabs = [record for record in records if record.ifc_class == "IfcSlab"]
        interfloor_beams = [
            record for record in records
            if record.ifc_class == "IfcBeam"
            and record.psets["BIMPro_Source"]["CapaDXF"]
            == "INFERRED_INTERFLOOR_COLUMN_TIE_BEAM"
        ]
        interfloor = next(
            record for record in slabs
            if record.psets["BIMPro_Construction"]["SystemType"]
            == "STRUCTURAL_CONCRETE_INTERFLOOR_SLAB"
        )
        self.assertEqual(
            {record.storey for record in records if record.category == "Muros"},
            {"Planta Baja", "Planta Alta"},
        )
        self.assertEqual(stats["inferred_interfloor_slabs"]["generated"], 1)
        self.assertEqual(interfloor.storey, "Planta Baja")
        self.assertAlmostEqual(min(point[2] for point in interfloor.verts), 3.2)
        self.assertAlmostEqual(max(point[2] for point in interfloor.verts), 3.35)
        self.assertFalse(interfloor_beams)
        self.assertEqual(stats["inferred_interfloor_beams"]["generated"], 0)
        self.assertEqual(
            stats["inferred_interfloor_beams"]["status"],
            "NO_SOURCE_COLUMNS_AT_INTERFLOOR",
        )
        self.assertTrue(stats["inferred_roof"]["generated"])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "two-level-layers.ifc"
            build_ifc(
                records,
                storeys,
                "Two-level wall layers",
                "Test",
                "Test",
                str(output),
                twin=False,
            )
            model = ifcopenshell.open(str(output))
        self.assertEqual(len(model.by_type("IfcSlab")), 3)
        roof_beam_count = stats["inferred_roof_beams"]["generated"]
        self.assertGreater(roof_beam_count, 0)
        self.assertEqual(
            len(model.by_type("IfcBeam")),
            roof_beam_count,
        )
        takeoff = build_takeoff(records)
        beam_items = [
            item for item in takeoff["items"]
            if item["ifc_class"] == "IfcBeam"
        ]
        self.assertEqual(len(beam_items), roof_beam_count)
        self.assertTrue(all(
            item["construction"]["material_status"]
            == "STRUCTURAL_SPECIFICATION_PENDING"
            and item["construction"]["cost_status"]
            == "PENDING_BUDGET_AND_MARKET_REFERENCE"
            for item in beam_items
        ))

    def test_interfloor_beams_require_slab_and_source_columns(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        for level in (1, 2):
            layer = f"A-MUROS-FLOOR{level}"
            add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12, layer)
        stats = {}

        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys_from_dxf(document, default_storeys()),
            unit_override="m",
            stats=stats,
            roof_configuration="none",
        )

        inferred_beams = [
            record for record in records
            if record.ifc_class == "IfcBeam"
            and record.psets["BIMPro_Source"]["CapaDXF"]
            == "INFERRED_INTERFLOOR_COLUMN_TIE_BEAM"
        ]
        self.assertFalse(inferred_beams)
        self.assertEqual(stats["inferred_interfloor_beams"]["generated"], 0)
        self.assertEqual(
            stats["inferred_interfloor_beams"]["status"],
            "NO_INTERFLOOR_SLAB",
        )
        self.assertEqual(
            stats["inferred_interfloor_beams"]["wall_storeys"],
            ["Planta Baja", "Planta Alta"],
        )
        self.assertFalse(any(record.ifc_class == "IfcSlab" for record in records))

    def test_existing_interfloor_beam_is_preserved_without_inference(self):
        def column_record(name, x, handle):
            corners = [
                (x - 0.15, -0.15), (x + 0.15, -0.15),
                (x + 0.15, 0.15), (x - 0.15, 0.15),
            ]
            verts = (
                [(px, py, 0.0) for px, py in corners]
                + [(px, py, 6.4) for px, py in corners]
            )
            return MeshRec(
                name=name,
                category="Columnas",
                ifc_class="IfcColumn",
                storey="Planta Baja",
                elev=0.0,
                color=(0.5, 0.5, 0.5, 0.0),
                verts=verts,
                tris=[],
                psets={"BIMPro_Source": {"Origin": "DXF", "CapaDXF": "COLUM"}},
                handle=handle,
            )

        slab_corners = [(0, -1), (6, -1), (6, 1), (0, 1)]
        slab_verts = (
            [(x, y, 3.0) for x, y in slab_corners]
            + [(x, y, 3.15) for x, y in slab_corners]
        )
        beam_corners = [(0, -0.06), (6, -0.06), (6, 0.06), (0, 0.06)]
        beam_verts = (
            [(x, y, 2.8) for x, y in beam_corners]
            + [(x, y, 3.0) for x, y in beam_corners]
        )
        slab = MeshRec(
            name="Losa intermedia",
            category="Losas",
            ifc_class="IfcSlab",
            storey="Planta Baja",
            elev=3.0,
            color=(0.5, 0.5, 0.5, 0.0),
            verts=slab_verts,
            tris=[],
            psets={"BIMPro_Source": {}},
            handle="",
        )
        beam = MeshRec(
            name="Viga DXF",
            category="Vigas",
            ifc_class="IfcBeam",
            storey="Planta Baja",
            elev=2.8,
            color=(0.5, 0.5, 0.5, 0.0),
            verts=beam_verts,
            tris=[],
            psets={"BIMPro_Source": {}},
            handle="B1",
        )
        records = [column_record("Pilar A", 0.0, "C1"),
                   column_record("Pilar B", 6.0, "C2"), slab, beam]
        stats = {}

        storeys = [Storey("Planta Baja", 0, 3), Storey("Planta Alta", 3, 6)]
        _add_interfloor_support_beams_for_storeys(records, storeys, stats)

        self.assertEqual(
            sum(record.ifc_class == "IfcBeam" for record in records),
            1,
        )
        self.assertEqual(stats["inferred_interfloor_beams"]["generated"], 0)
        self.assertEqual(
            stats["inferred_interfloor_beams"]["status"],
            "CANDIDATES_ONLY_NOT_CREATED",
        )
        self.assertEqual(
            len(stats["inferred_interfloor_beams"]["candidate_spans"]),
            1,
        )

    def test_interfloor_column_alignment_reports_spans_but_creates_no_beams(self):
        def column_record(name, x, y, handle, origin="DXF"):
            corners = [
                (x - 0.15, y - 0.15), (x + 0.15, y - 0.15),
                (x + 0.15, y + 0.15), (x - 0.15, y + 0.15),
            ]
            verts = (
                [(px, py, 0.0) for px, py in corners]
                + [(px, py, 6.4) for px, py in corners]
            )
            return MeshRec(
                name=name,
                category="Columnas",
                ifc_class="IfcColumn",
                storey="Planta Baja",
                elev=0.0,
                color=(0.5, 0.5, 0.5, 0.0),
                verts=verts,
                tris=[],
                psets={"BIMPro_Source": {"Origin": origin, "CapaDXF": "COLUM"}},
                handle=handle,
            )

        def box_record(name, category, ifc_class, storey, bounds, bottom_z, top_z):
            x0, y0, x1, y1 = bounds
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            verts = (
                [(x, y, bottom_z) for x, y in corners]
                + [(x, y, top_z) for x, y in corners]
            )
            return MeshRec(
                name=name,
                category=category,
                ifc_class=ifc_class,
                storey=storey,
                elev=bottom_z,
                color=(0.5, 0.5, 0.5, 0.0),
                verts=verts,
                tris=[],
                psets={"BIMPro_Source": {}},
                handle="",
            )

        records = [
            column_record("Pilar 1", 0.0, 0.0, "C1"),
            column_record("Pilar 2", 3.0, 0.0, "C2"),
            column_record("Pilar 3", 6.0, 0.0, "C3"),
            column_record("Columna conceptual", 4.5, 0.0, "AUTO1", "GENERATED"),
            box_record(
                "Muro superior", "Muros", "IfcWall", "Planta Alta",
                (0.0, 1.45, 6.0, 1.55), 3.2, 6.4,
            ),
            box_record(
                "Losa intermedia", "Losas", "IfcSlab", "Planta Baja",
                (-0.5, -0.5, 6.5, 2.0), 3.2, 3.35,
            ),
        ]
        stats = {}
        storeys = [Storey("Planta Baja", 0.0, 3.2), Storey("Planta Alta", 3.2, 6.4)]

        _add_interfloor_support_beams_for_storeys(records, storeys, stats)

        beams = [
            record for record in records
            if record.ifc_class == "IfcBeam"
            and record.category == "Vigas"
        ]
        self.assertEqual(beams, [])
        self.assertEqual(stats["inferred_interfloor_beams"]["generated"], 0)
        def column_record(name, x, y, handle, origin="DXF"):
            corners = [
                (x - 0.15, y - 0.15), (x + 0.15, y - 0.15),
                (x + 0.15, y + 0.15), (x - 0.15, y + 0.15),
            ]
            verts = (
                [(px, py, 0.0) for px, py in corners]
                + [(px, py, 6.4) for px, py in corners]
            )
            return MeshRec(
                name=name,
                category="Columnas",
                ifc_class="IfcColumn",
                storey="Planta Baja",
                elev=0.0,
                color=(0.5, 0.5, 0.5, 0.0),
                verts=verts,
                tris=[],
                psets={"BIMPro_Source": {"Origin": origin, "CapaDXF": "COLUM"}},
                handle=handle,
            )

        def box_record(name, category, ifc_class, storey, bounds, bottom_z, top_z):
            x0, y0, x1, y1 = bounds
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            verts = (
                [(x, y, bottom_z) for x, y in corners]
                + [(x, y, top_z) for x, y in corners]
            )
            return MeshRec(
                name=name,
                category=category,
                ifc_class=ifc_class,
                storey=storey,
                elev=bottom_z,
                color=(0.5, 0.5, 0.5, 0.0),
                verts=verts,
                tris=[],
                psets={"BIMPro_Source": {}},
                handle="",
            )

        records = [
            column_record("Pilar 1", 0.0, 0.0, "C1"),
            column_record("Pilar 2", 3.0, 0.0, "C2"),
            column_record("Pilar 3", 6.0, 0.0, "C3"),
            column_record("Columna conceptual", 4.5, 0.0, "AUTO1", "GENERATED"),
            box_record(
                "Muro superior", "Muros", "IfcWall", "Planta Alta",
                (0.0, 1.45, 6.0, 1.55), 3.2, 6.4,
            ),
            box_record(
                "Losa intermedia", "Losas", "IfcSlab", "Planta Baja",
                (-0.5, -0.5, 6.5, 2.0), 3.2, 3.35,
            ),
        ]
        stats = {}
        storeys = [Storey("Planta Baja", 0.0, 3.2), Storey("Planta Alta", 3.2, 6.4)]

        _add_interfloor_support_beams_for_storeys(records, storeys, stats)

        beams = [
            record for record in records
            if record.ifc_class == "IfcBeam" and record.category == "Vigas"
        ]
        self.assertEqual(beams, [])
        self.assertEqual(stats["inferred_interfloor_beams"]["generated"], 0)
        self.assertEqual(
            stats["inferred_interfloor_beams"]["status"],
            "CANDIDATES_ONLY_NOT_CREATED",
        )
        candidates = stats["inferred_interfloor_beams"]["candidate_spans"]
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["start_xy_m"], [0.0, 0.0])
        self.assertEqual(candidates[0]["end_xy_m"], [3.0, 0.0])
        self.assertAlmostEqual(candidates[0]["centerline_length_m"], 3.0)
        self.assertAlmostEqual(candidates[0]["slab_lower_face_elevation_m"], 3.2)
        self.assertAlmostEqual(candidates[0]["slab_upper_face_elevation_m"], 3.35)
        self.assertAlmostEqual(candidates[0]["target_beam_top_elevation_m"], 3.35)
        self.assertIsNone(candidates[0]["section_base_m"])
        self.assertIsNone(candidates[0]["section_height_m"])

    def test_generates_roof_and_conceptual_beams_for_single_storey_residential_house(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12)
        stats = {}

        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys_from_dxf(document, default_storeys()),
            unit_override="m",
            stats=stats,
            roof_configuration="residential-slabs-015",
        )

        self.assertEqual(stats["inferred_interfloor_slabs"]["generated"], 0)
        self.assertTrue(stats["inferred_roof"]["generated"])
        self.assertGreater(stats["inferred_roof_beams"]["generated"], 0)
        self.assertEqual(
            stats["inferred_roof_beams"]["status"],
            "VISUALIZATION_ONLY_NOT_VERIFIED_FOR_CONSTRUCTION_OR_COSTING",
        )
        self.assertEqual(
            stats["inferred_roof_beams"]["profile"],
            "FLAT",
        )
        roof_beams = [
            record for record in records
            if record.psets["BIMPro_Source"]["CapaDXF"] == "INFERRED_ROOF_BEAM"
        ]
        self.assertEqual(
            len(roof_beams),
            stats["inferred_roof_beams"]["generated"],
        )
        self.assertTrue(all(
            record.psets["BIMPro_Construction"]["StructuralDesignStatus"]
            == "NOT_DESIGNED"
            and record.psets["BIMPro_Construction"]["ConstructionUse"]
            == "VISUALIZATION_ONLY_NOT_FOR_CONSTRUCTION_OR_COSTING"
            for record in roof_beams
        ))
        self.assertEqual(
            sum(record.category == "Cubiertas" for record in records),
            1,
        )

    def test_generates_pitched_roof_beams_for_one_storey_without_floor_markers(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12)
        stats = {}

        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys_from_dxf(document, default_storeys()),
            unit_override="m",
            stats=stats,
            roof_configuration="residential-slabs-015-pitched",
        )

        self.assertEqual(stats["inferred_roof"]["profile"], "PITCHED_GABLE")
        self.assertEqual(stats["inferred_roof_beams"]["profile"], "PITCHED")
        self.assertGreater(stats["inferred_roof_beams"]["generated"], 0)
        self.assertTrue(any(
            record.psets["BIMPro_Construction"]["MemberRole"]
            == "CONCEPTUAL_PITCHED_ROOF_RAFTER"
            for record in records
            if record.psets["BIMPro_Source"]["CapaDXF"] == "INFERRED_ROOF_BEAM"
        ))

    def test_does_not_infer_roof_beams_when_roof_configuration_is_none(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12)
        stats = {}

        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys_from_dxf(document, default_storeys()),
            unit_override="m",
            stats=stats,
            roof_configuration="none",
        )

        self.assertEqual(
            stats["inferred_roof_beams"]["status"],
            "DISABLED_BY_ROOF_CONFIGURATION",
        )
        self.assertFalse(any(
            record.psets["BIMPro_Source"]["CapaDXF"] == "INFERRED_ROOF_BEAM"
            for record in records
        ))

    def test_source_roof_beam_does_not_suppress_other_conceptual_roof_beams(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        add_rectangle_wall_pairs(modelspace, 0, 0, 6, 4, 0.12)
        storeys = storeys_from_dxf(document, default_storeys())
        records = extract_meshes(
            document,
            DEFAULT_RULES,
            storeys,
            unit_override="m",
            roof_configuration="none",
        )
        storey_name = storeys[-1].name
        roof = MeshRec(
            name="Cubierta fuente",
            category="Cubiertas",
            ifc_class="IfcRoof",
            storey=storey_name,
            elev=2.85,
            color=(0.5, 0.5, 0.5, 0.0),
            verts=[
                (0, 0, 2.85), (6, 0, 2.85), (6, 4, 2.85), (0, 4, 2.85),
                (0, 0, 3.0), (6, 0, 3.0), (6, 4, 3.0), (0, 4, 3.0),
            ],
            tris=[],
            psets={
                "BIMPro_Roof": {
                    "RoofType": "ACCESSIBLE_FLAT_SLAB",
                    "Thickness_m": 0.15,
                },
                "BIMPro_Construction": {"Thickness_m": 0.15},
                "BIMPro_Source": {"CapaDXF": "SOURCE_ROOF"},
            },
            handle="",
        )
        source_beam = MeshRec(
            name="Viga de cubierta dibujada",
            category="Vigas",
            ifc_class="IfcBeam",
            storey=storey_name,
            elev=2.8,
            color=(0.5, 0.5, 0.5, 0.0),
            verts=[
                (0, 0, 2.8), (6, 0, 2.8), (6, 0.2, 2.8), (0, 0.2, 2.8),
                (0, 0, 3.0), (6, 0, 3.0), (6, 0.2, 3.0), (0, 0.2, 3.0),
            ],
            tris=[],
            psets={"BIMPro_Source": {"CapaDXF": "STR-BEAM"}},
            handle="",
        )
        records.extend([roof, source_beam])
        stats = {}

        _add_provisional_roof_beams(records, storeys, stats, "flat")

        generated = stats["inferred_roof_beams"]["generated"]
        self.assertGreater(generated, 0)
        self.assertIn(source_beam, records)
        self.assertEqual(
            sum(
                record.psets.get("BIMPro_Source", {}).get("CapaDXF")
                == "INFERRED_ROOF_BEAM"
                for record in records
            ),
            generated,
        )

        duplicate_stats = {}
        _add_provisional_roof_beams(records, storeys, duplicate_stats, "flat")

        self.assertEqual(duplicate_stats["inferred_roof_beams"]["generated"], 0)
        self.assertEqual(
            duplicate_stats["inferred_roof_beams"]["skipped_existing"],
            generated,
        )

    def test_assumes_opening_to_wall_association_only_within_sixty_centimeters(self):
        records = make_opening_wall_records(window_center_y=0.45)
        stats = {}

        result = _segment_walls_for_openings(records, stats)
        opening = next(record for record in result if record.ifc_class == "IfcWindow")

        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(
            opening.psets["BIMPro_Opening"]["WallAssociationStatus"],
            "ASSUMED_WITHIN_0_60M",
        )
        self.assertEqual(
            stats["wall_openings_review_required"][0]["reason"],
            "ASSUMED_WALL_WITHIN_0_60M",
        )

    def test_corrects_opening_twenty_centimeters_from_parallel_wall(self):
        records = make_opening_wall_records(window_center_y=0.20)
        stats = {}

        result = _segment_walls_for_openings(records, stats)
        opening = next(record for record in result if record.ifc_class == "IfcWindow")

        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(
            opening.psets["BIMPro_Opening"]["WallAssociationStatus"],
            "CORRECTED_NEAREST_WALL",
        )
        self.assertEqual(stats["wall_openings_corrected_count"], 1)
        self.assertAlmostEqual(
            stats["wall_openings_corrected"][0]["distance_m"],
            0.20,
        )

    def test_leaves_opening_pending_when_no_wall_is_within_sixty_centimeters(self):
        records = make_opening_wall_records(wall_centers_y=(1.0,))
        stats = {}

        result = _segment_walls_for_openings(records, stats)

        self.assertEqual(stats["wall_openings_cut_count"], 0)
        window = next(record for record in result if record.ifc_class == "IfcWindow")
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallCutStatus"],
            "NO_COMPATIBLE_WALL",
        )
        self.assertEqual(
            stats["wall_openings_unapplied"][0]["reason"],
            "NO_COMPATIBLE_WALL",
        )

    def test_segments_source_walls_around_explicit_windows_and_doors(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((0, 0), (5, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0, 0.12), (5, 0.12), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(2.0, 0), (3.0, 0), (3.0, 0.08), (2.0, 0.08)],
            close=True,
            dxfattribs={"layer": "A-VENTANAS"},
        )
        modelspace.add_lwpolyline(
            [(3.5, 0), (4.4, 0), (4.4, 0.08), (3.5, 0.08)],
            close=True,
            dxfattribs={"layer": "A-PUERTAS"},
        )
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        walls = [record for record in records if record.category == "Muros"]
        window = next(record for record in records if record.ifc_class == "IfcWindow")
        door = next(record for record in records if record.ifc_class == "IfcDoor")
        self.assertEqual(stats["wall_openings_cut_count"], 2)
        self.assertEqual(window.psets["BIMPro_Opening"]["WallCutStatus"], "SEGMENTED")
        self.assertEqual(door.psets["BIMPro_Opening"]["WallCutStatus"], "SEGMENTED")
        self.assertAlmostEqual(min(point[2] for point in window.verts), 0.9)
        self.assertAlmostEqual(max(point[2] for point in window.verts), 2.1)

        def wall_contains(x, y, z):
            return any(
                min(point[0] for point in wall.verts) <= x <= max(point[0] for point in wall.verts)
                and min(point[1] for point in wall.verts) <= y <= max(point[1] for point in wall.verts)
                and min(point[2] for point in wall.verts) <= z <= max(point[2] for point in wall.verts)
                for wall in walls
            )

        self.assertTrue(wall_contains(2.5, 0, 0.45))
        self.assertTrue(wall_contains(2.5, 0, 2.4))
        self.assertFalse(wall_contains(2.5, 0, 1.5))
        self.assertFalse(wall_contains(3.95, 0, 1.0))
        self.assertTrue(wall_contains(3.95, 0, 2.4))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "wall-openings.ifc"
            build_ifc(
                records, default_storeys(), "Wall openings", "Test", "Test",
                str(output), twin=False,
            )
            model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)
            self.assertEqual(logger.statements, [])
            self.assertEqual(len(model.by_type("IfcWall")), len(walls))
            openings = model.by_type("IfcOpeningElement")
            self.assertEqual(len(openings), 2)
            self.assertEqual(len(model.by_type("IfcRelVoidsElement")), 2)
            self.assertEqual(len(model.by_type("IfcRelFillsElement")), 2)
            self.assertTrue(all(
                len(opening.VoidsElements) == 1
                and len(opening.HasFillings) == 1
                for opening in openings
            ))
            window_psets = ifcopenshell.util.element.get_psets(
                model.by_type("IfcWindow")[0],
            )
            self.assertEqual(
                window_psets["Pset_BIMPro_Opening"]["WallCutStatus"],
                "SEGMENTED",
            )

    def test_cuts_wall_segments_at_opening_endpoints_and_partial_overlap(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_line((0.0, 0.0), (5.0, 0.0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0.0, 0.12), (5.0, 0.12), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_lwpolyline(
            [(1.2, 0.04), (2.8, 0.04), (2.8, 0.08), (1.2, 0.08)],
            close=True,
            dxfattribs={"layer": "A-PUERTAS"},
        )
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        door = next(record for record in records if record.ifc_class == "IfcDoor")
        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(door.psets["BIMPro_Opening"]["WallCutStatus"], "SEGMENTED")
        walls = [record for record in records if record.ifc_class == "IfcWall"]
        self.assertFalse(any(
            min(
                max(point[0] for point in wall.verts),
                2.8,
            ) - max(min(point[0] for point in wall.verts), 1.2) > 0.01
            and min(point[2] for point in wall.verts) < 1.0
            and max(point[2] for point in wall.verts) > 1.0
            for wall in walls
        ))

    def test_selects_nearest_wall_when_multiple_walls_are_compatible(self):
        records = make_opening_wall_records((0.0, 0.15))
        stats = {}

        windows = [record for record in records if record.ifc_class == "IfcWindow"]
        result = _segment_walls_for_openings(records, stats)
        window = next(record for record in result if record.ifc_class == "IfcWindow")
        self.assertEqual(len(windows), 1)
        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallCutStatus"],
            "SEGMENTED",
        )
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallHandle"],
            "WALL-1",
        )
        self.assertEqual(stats["wall_openings_unapplied"], [])

    def test_ambiguous_nearest_wall_is_cut_and_marked_for_review(self):
        records = make_opening_wall_records()
        wall = next(record for record in records if record.ifc_class == "IfcWall")
        duplicate_wall = replace(wall, name="Duplicate wall", handle="DUPLICATE-WALL")
        stats = {}

        result = _segment_walls_for_openings(
            [*records, duplicate_wall],
            stats,
        )
        window = next(record for record in result if record.ifc_class == "IfcWindow")

        self.assertEqual(stats["wall_openings_cut_count"], 1)
        self.assertEqual(
            window.psets["BIMPro_Opening"]["WallAssociationStatus"],
            "AMBIGUOUS_NEAREST_WALL",
        )
        self.assertEqual(
            stats["wall_openings_review_required"][0]["reason"],
            "AMBIGUOUS_MULTIPLE_WALLS",
        )

    def test_keeps_mixed_layer_window_ambiguous_when_wall_gap_exceeds_ten_cm(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (2.5, 2.0)})
        corners = [(0, 0), (5, 0), (5, 4), (0, 4)]
        for index, start in enumerate(corners):
            modelspace.add_line(
                start, corners[(index + 1) % len(corners)],
                dxfattribs={"layer": "A-MUROS"},
            )
        modelspace.add_line((2.4, 0), (2.4, 4), dxfattribs={"layer": "A-MUROS"})
        layer = "A-PUERTASVENTANAS"
        modelspace.add_lwpolyline(
            [(2.0, 1.0), (2.05, 1.0), (2.05, 1.9), (2.0, 1.9)],
            close=True, dxfattribs={"layer": layer},
        )
        modelspace.add_lwpolyline(
            [(2.1, 1.0), (2.15, 1.0), (2.15, 1.9), (2.1, 1.9)],
            close=True, dxfattribs={"layer": layer},
        )
        for x in (2.0, 2.05, 2.1, 2.15, 2.075):
            modelspace.add_line((x, 1.0), (x, 1.9), dxfattribs={"layer": layer})
        stats = {}

        records = extract_meshes(document, DEFAULT_RULES, default_storeys(), stats=stats)

        self.assertFalse(any(record.category == "Ventanas" for record in records))
        self.assertEqual(stats["unattached_windows_excluded"], 1)
        excluded = next(
            item for item in stats["excluded_entities"]
            if item["reason"] == "WINDOW_NOT_ATTACHED_TO_WALL"
        )
        self.assertEqual(excluded["classification_status"], "AMBIGUOUS")

    def test_groups_inserted_furniture_with_block_name_and_plan_placement(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        block = document.blocks.new("cama king size")
        block.add_lwpolyline(
            [(0, 0), (2000, 0), (2000, 1500), (0, 1500)],
            close=True,
            dxfattribs={"layer": "0"},
        )
        block.add_line((200, 200), (800, 200), dxfattribs={"layer": "0"})
        document.modelspace().add_text("PLANTA BAJA", dxfattribs={"insert": (0, 1000)})
        document.modelspace().add_text("PLANTA ALTA", dxfattribs={"insert": (1200, 1000)})
        document.modelspace().add_line(
            (-10000, 0), (10000, 0), dxfattribs={"layer": "A-MUROS"}
        )
        insert = document.modelspace().add_blockref(
            "cama king size",
            (1000, 1000),
            dxfattribs={"layer": "A-MOBILIARIO", "rotation": 90},
        )
        chair_block = document.blocks.new("silla1")
        chair_block.add_circle((0, 0), 400, dxfattribs={"layer": "0"})
        document.modelspace().add_blockref("silla1", (7000, 1000), dxfattribs={"layer": "0"})

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        furniture = [record for record in records if record.category == "Mobiliario"]
        self.assertEqual(len(furniture), 2)
        bed = next(record for record in furniture if record.name.startswith("cama king size"))
        chair = next(record for record in furniture if record.name.startswith("silla1"))
        self.assertTrue(bed.name.startswith("cama king size"))
        self.assertEqual(bed.psets["BIMPro_Source"]["BloqueDXF"], "cama king size")
        self.assertEqual(bed.handle, insert.dxf.handle)
        self.assertEqual(bed.ifc_class, "IfcFurnishingElement")
        self.assertEqual(bed.storey, "Planta Alta")
        self.assertEqual(bed.psets["BIMPro_Furniture"]["CatalogKey"], "CAMA_KING_SIZE")
        self.assertEqual(bed.psets["BIMPro_Furniture"]["CatalogBBoxWidth_m"], 2.0)
        self.assertAlmostEqual(max(point[2] for point in bed.verts), 0.55)
        self.assertAlmostEqual(max(point[0] for point in bed.verts) - min(point[0] for point in bed.verts), 1.5)
        self.assertAlmostEqual(max(point[1] for point in bed.verts) - min(point[1] for point in bed.verts), 2.0)
        self.assertEqual(chair.ifc_class, "IfcFurnishingElement")
        self.assertEqual(chair.psets["BIMPro_Source"]["CapaDXF"], "0")
        self.assertEqual(chair.psets["BIMPro_Furniture"]["CatalogKey"], "SILLA")

    def test_builds_ifc_spiral_stair_from_named_dxf_block(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_text(
            "PLANTA BAJA", dxfattribs={"insert": (5000, 7000)},
        )
        document.modelspace().add_text(
            "PLANTA ALTA", dxfattribs={"insert": (15000, 7000)},
        )
        block = document.blocks.new("ESCALERA_CARACOL")
        block.add_circle((0, 0), 1000, dxfattribs={"layer": "0"})
        document.modelspace().add_blockref(
            "ESCALERA_CARACOL", (5000, 7000), dxfattribs={"layer": "0"}
        )
        storeys = default_storeys()
        records = extract_meshes(document, DEFAULT_RULES, storeys)
        stair_record = next(record for record in records if record.ifc_class == "IfcStair")
        column_record = next(record for record in records if record.ifc_class == "IfcColumn")

        self.assertEqual(stair_record.psets["BIMPro_Stair"]["IfcPredefinedType"], "SPIRAL_STAIR")
        self.assertEqual(stair_record.psets["BIMPro_Stair"]["NumeroPeldanos"], 17)
        self.assertAlmostEqual(stair_record.psets["BIMPro_Stair"]["RadioExterior_m"], 1.0, places=2)
        self.assertEqual(stair_record.storey, "Planta Baja")
        self.assertEqual(column_record.psets["BIMPro_Stair"]["IfcPredefinedType"], "COLUMN")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "spiral-stair.ifc"
            build_ifc(records, storeys, "Spiral stair test", "Tester", "Test Lab", str(output), twin=False)
            model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)
            stair = model.by_type("IfcStair")[0]
            column = model.by_type("IfcColumn")[0]

        self.assertEqual(stair.PredefinedType, "SPIRAL_STAIR")
        self.assertEqual(stair.ObjectType, "Escalera de caracol paramétrica")
        self.assertEqual(column.PredefinedType, "COLUMN")
        self.assertEqual(logger.statements, [])

    def test_rejects_invalid_spiral_stair_dimensions(self):
        with self.assertRaisesRegex(ValueError, "Parámetros inválidos"):
            _spiral_stair_geometry(
                (0, 0),
                {
                    "radio_exterior": 0.5,
                    "radio_interior": 0.6,
                    "altura_piso": 3.0,
                    "num_peldanos": 16,
                    "angulo_total": 360.0,
                },
            )

    def test_extrudes_filled_furniture_solids_instead_of_leaving_flat_faces(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        document.modelspace().add_line(
            (-10000, 0), (10000, 0), dxfattribs={"layer": "A-MUROS"}
        )
        document.modelspace().add_solid(
            [(0, 0), (1000, 0), (1000, 500), (0, 500)],
            dxfattribs={"layer": "A-MOBILIARIO"},
        )

        records = extract_meshes(document, DEFAULT_RULES, default_storeys())

        furniture = next(record for record in records if record.category == "Mobiliario")
        self.assertAlmostEqual(max(point[2] for point in furniture.verts), 0.85)

    def test_missing_dxf_units_uses_meter_fallback_for_review(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = 0
        document.modelspace().add_lwpolyline(
            [(0, 0), (5000, 0), (5000, 4000), (0, 4000)],
            close=True,
            dxfattribs={"layer": "A-MUROS"},
        )

        self.assertEqual(unit_scale_to_meters(document), 1.0)

    def test_centimetre_and_inch_unit_overrides_are_supported(self):
        document = ezdxf.new("R2018", setup=True)

        self.assertAlmostEqual(unit_scale_to_meters(document, "cm"), 0.01)
        self.assertAlmostEqual(unit_scale_to_meters(document, "in"), 0.0254)

    def test_converts_ellipse_layer_geometry(self):
        with tempfile.TemporaryDirectory() as directory:
            document = ezdxf.new("R2018", setup=True)
            document.units = ezdxf.units.MM
            document.modelspace().add_ellipse(
                center=(0, 0),
                major_axis=(1000, 0),
                ratio=0.5,
                dxfattribs={"layer": "A-MUROS"},
            )
            path = Path(directory) / "ellipse.dxf"
            with path.open("w", encoding="cp1252") as stream:
                document.write(stream)
            records = extract_meshes(ezdxf.readfile(str(path)), DEFAULT_RULES, default_storeys())

        self.assertEqual(len(records), 1)
        self.assertGreater(len(records[0].tris), 0)
        self.assertAlmostEqual(max(p[0] for p in records[0].verts) - min(p[0] for p in records[0].verts), 2.0, places=3)

    def test_generates_valid_deterministic_ifc_guid(self):
        first = stable_guid("wall|handle|category")
        second = stable_guid("wall|handle|category")

        self.assertEqual(first, second)
        self.assertEqual(len(first), 22)
        self.assertIn(first[0], "0123")
        self.assertIsNone(validate_guid(first))

    def test_generates_unique_guids_for_same_name_on_different_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            records = extract_meshes(ezdxf.readfile(str(make_dxf(directory))), DEFAULT_RULES, default_storeys())

        furniture = [record for record in records if record.category == "Mobiliario"]
        guids = [mesh_guid(record) for record in furniture]

        self.assertEqual(len(furniture), 2)
        self.assertEqual(len(set(guids)), 2)
        self.assertTrue(all(validate_guid(guid) is None for guid in guids))

    def test_builds_ifc_with_spatial_structure_without_synthetic_sensors_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            source = make_dxf(directory)
            document = ezdxf.readfile(str(source))
            storeys = default_storeys()
            records = extract_meshes(document, DEFAULT_RULES, storeys)
            output = Path(directory) / "model.ifc"
            result = build_ifc(
                records, storeys, "Test", "Tester", "Test Lab", str(output),
            )
            model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)

            self.assertGreater(len(records), 0)
            self.assertEqual(logger.statements, [])
            self.assertEqual(model.schema, "IFC4")
            self.assertEqual(
                [storey.Name for storey in model.by_type("IfcBuildingStorey")],
                ["Planta Baja"],
            )
            self.assertGreater(len(model.by_type("IfcWall")), 0)
            self.assertGreater(len(model.by_type("IfcSpace")), 0)
            self.assertEqual(len(model.by_type("IfcSensor")), 0)
            self.assertEqual(result["sensors"], [])
            mep_systems = model.by_type("IfcDistributionSystem")
            self.assertEqual(len(mep_systems), 0)
            self.assertEqual(result["mep_system_proposals"], [])
            wall = model.by_type("IfcWall")[0]
            body_item = wall.Representation.Representations[0].Items[0]
            style_item = next(item for item in model.by_type("IfcStyledItem") if item.Item == body_item)
            rendering = style_item.Styles[0].Styles[0].Styles[0]
            self.assertEqual(
                (rendering.SurfaceColour.Red, rendering.SurfaceColour.Green, rendering.SurfaceColour.Blue),
                (1.0, 1.0, 1.0),
            )

    def test_mep_layer_and_block_rules_require_explicit_discipline_evidence(self):
        cases = [
            ("E-LUCES", None, "IfcLightFixture", "electrical"),
            ("0", "LUMINARIA", "IfcLightFixture", "electrical"),
            ("0", "TOMACORRIENTE", "IfcOutlet", "electrical"),
            ("0", "TABLERO ELECTRICO", "IfcElectricDistributionBoard", "electrical"),
            ("P-AGUA", None, "IfcPipeSegment", "water"),
            ("G-GAS", None, "IfcPipeSegment", "gas"),
            ("0", "LAVABO PEDESTAL", "IfcSanitaryTerminal", "water"),
            ("0", "DUCTO HVAC", "IfcDuctSegment", "hvac"),
            ("0", "DIFUSOR", "IfcAirTerminal", "hvac"),
            ("0", "ROCIADOR", "IfcFireSuppressionTerminal", "fire"),
        ]
        for layer, block_name, expected_class, expected_discipline in cases:
            with self.subTest(layer=layer, block_name=block_name):
                rule, status, evidence = _rule_for_element(
                    layer, block_name, DEFAULT_RULES,
                )
                self.assertEqual(rule.ifc_class, expected_class)
                self.assertEqual(rule.mep_discipline, expected_discipline)
                self.assertEqual(status, "PROPOSED")
                self.assertTrue(evidence.startswith("BLOCK_NAME:" if block_name else "LAYER_RULE:"))

        door_rule, status, evidence = _rule_for_element(
            "A-PUERTASVENTANAS",
            "puerta 0.90",
            DEFAULT_RULES,
            ("IfcWindow", "GEOMETRIC_WINDOW_EVIDENCE"),
        )
        self.assertEqual(door_rule.ifc_class, "IfcDoor")
        self.assertEqual(status, "INFERRED_REQUIRES_REVIEW")
        self.assertIn("BLOCK_NAME:puerta 0.90", evidence)

        ambiguous_rule, status, _ = _rule_for_element(
            "A-PUERTASVENTANAS", None, DEFAULT_RULES,
        )
        self.assertEqual(ambiguous_rule.kind, "ignore")
        self.assertEqual(status, "AMBIGUOUS")
        ungrounded_rule, status, _ = _rule_for_element(
            "A-TUBERIA", None, DEFAULT_RULES,
        )
        self.assertIsNone(ungrounded_rule.mep_discipline)
        self.assertEqual(status, "UNCLASSIFIED")

    def test_small_explicit_mep_dxf_creates_grouped_ifc_systems_and_viewer_metadata(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.M
        modelspace = document.modelspace()
        layers = (
            ("E-LUCES", 0.0),
            ("E-TOMAS", 1.0),
            ("E-TABLERO", 2.0),
            ("P-AGUA", 3.0),
            ("G-GAS", 4.0),
            ("H-DUCTO", 5.0),
            ("H-DIFUSOR", 6.0),
            ("I-INCENDIO", 7.0),
        )
        for layer, x in layers:
            modelspace.add_lwpolyline(
                [(x, 0), (x + 0.2, 0), (x + 0.2, 0.2), (x, 0.2)],
                close=True,
                dxfattribs={"layer": layer},
            )
        sanitary_block = document.blocks.new("LAVABO PEDESTAL")
        sanitary_block.add_lwpolyline(
            [(0, 0), (0.4, 0), (0.4, 0.3), (0, 0.3)],
            close=True,
        )
        modelspace.add_blockref(
            "LAVABO PEDESTAL", (9.0, 0.0),
            dxfattribs={"layer": "A-MOBILIARIO FIJO"},
        )
        storeys = default_storeys()
        records = extract_meshes(document, DEFAULT_RULES, storeys)
        self.assertEqual(
            {
                (record.ifc_class, record.psets["BIMPro_MEP"]["Discipline"])
                for record in records
            },
            {
                ("IfcLightFixture", "electrical"),
                ("IfcOutlet", "electrical"),
                ("IfcElectricDistributionBoard", "electrical"),
                ("IfcPipeSegment", "water"),
                ("IfcPipeSegment", "gas"),
                ("IfcSanitaryTerminal", "water"),
                ("IfcDuctSegment", "hvac"),
                ("IfcAirTerminal", "hvac"),
                ("IfcFireSuppressionTerminal", "fire"),
            },
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "explicit-mep.ifc"
            result = build_ifc(records, storeys, "MEP fixture", "Tester", "Test Lab", str(output), twin=False)
            model = ifcopenshell.open(str(output))
            self.assertEqual(
                validate_mep_ifc_model(model, result["mep_system_proposals"]),
                {
                    "status": "PASS",
                    "system_count": 5,
                    "grouped_component_count": 9,
                },
            )
            invalid_proposals = [dict(proposal) for proposal in result["mep_system_proposals"]]
            invalid_proposals[0]["component_count"] += 1
            with self.assertRaisesRegex(ValueError, "reporte declara"):
                validate_mep_ifc_model(model, invalid_proposals)
            water_relation = next(
                relation for relation in model.by_type("IfcRelAssignsToGroup")
                if relation.RelatingGroup.Name == "Agua potable y sanitaria (Water Supply)"
            )
            water_members = water_relation.RelatedObjects
            water_relation.RelatedObjects = water_members[:1]
            with self.assertRaisesRegex(ValueError, "agrupa"):
                validate_mep_ifc_model(model, result["mep_system_proposals"])
            water_relation.RelatedObjects = water_members
            logger = json_logger()
            validate(str(output), logger, express_rules=True)
            self.assertEqual(logger.statements, [])
            self.assertEqual(len(model.by_type("IfcLightFixture")), 1)
            self.assertEqual(len(model.by_type("IfcOutlet")), 1)
            self.assertEqual(len(model.by_type("IfcElectricDistributionBoard")), 1)
            self.assertEqual(len(model.by_type("IfcPipeSegment")), 2)
            self.assertEqual(len(model.by_type("IfcSanitaryTerminal")), 1)
            self.assertEqual(len(model.by_type("IfcDuctSegment")), 1)
            self.assertEqual(len(model.by_type("IfcAirTerminal")), 1)
            self.assertEqual(len(model.by_type("IfcFireSuppressionTerminal")), 1)
            self.assertEqual(len(model.by_type("IfcCableSegment")), 0)

            systems = {
                ifcopenshell.util.element.get_psets(system)["Pset_BIMPro_ConceptualSystem"]["Discipline"]: system
                for system in model.by_type("IfcDistributionSystem")
            }
            expected_members = {
                "water": 2, "gas": 1, "electrical": 3, "hvac": 2, "fire": 1,
            }
            for discipline, member_count in expected_members.items():
                with self.subTest(discipline=discipline):
                    system = systems[discipline]
                    system_pset = ifcopenshell.util.element.get_psets(system)[
                        "Pset_BIMPro_ConceptualSystem"
                    ]
                    self.assertEqual(system_pset["Status"], "SOURCE_GEOMETRY_REQUIRES_REVIEW")
                    self.assertEqual(len(system.IsGroupedBy), 1)
                    self.assertEqual(
                        len(system.IsGroupedBy[0].RelatedObjects), member_count,
                    )

        viewer_geometry, viewer_metadata = build_viewer_payload(
            records, storeys, [], "MEP fixture",
        )
        self.assertEqual(
            {item[0] for item in viewer_geometry},
            {
                "MEP - Electricidad", "MEP - Agua", "MEP - Gas",
                "MEP - HVAC", "MEP - Incendio", "Sanitarios",
            },
        )
        self.assertEqual(
            {
                item["psets"]["BIMPro_MEP"]["Discipline"]
                for item in viewer_metadata["elems"].values()
            },
            {"electrical", "water", "gas", "hvac", "fire"},
        )

    def test_auto_completes_sparse_two_storey_house_as_reviewable_ifc(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (5500, 5000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (20500, 5000)})
        paper = document.paperspace()
        paper.add_text("Generic two-storey house")
        paper.add_text("11000")
        paper.add_text("9000")
        stats = {}
        records = extract_meshes(
            document,
            DEFAULT_RULES,
            default_storeys(),
            stats=stats,
            source_filename="generic-house-s-101.dxf",
            auto_completion=True,
        )
        generated = [
            record for record in records
            if record.psets.get("BIMPro_AutoGeneration", {}).get("Profile")
            == "RESIDENTIAL_GENERIC_TWO_STOREY"
        ]
        generated_classes = {record.ifc_class for record in generated}
        self.assertEqual(
            stats["auto_completion"]["status"],
            "GENERATED_CONCEPTUAL_REVIEW_REQUIRED",
        )
        self.assertTrue(
            {"IfcWall", "IfcDoor", "IfcWindow", "IfcSpace", "IfcSlab",
             "IfcColumn", "IfcBeam", "IfcFooting", "IfcBuildingElementProxy"}
            .issubset(generated_classes)
        )
        self.assertTrue(all(
            record.psets["BIMPro_AutoGeneration"]["ControlReady"] is False
            for record in generated
        ))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "generated.ifc"
            result = build_ifc(
                records, default_storeys(), "S-101", "Tester", "Test Lab", str(output),
            )
            viewer_geometry, viewer_metadata = build_viewer_payload(
                records, default_storeys(), result["sensors"], "S-101",
            )
            model = ifcopenshell.open(str(output))
            logger = json_logger()
            validate(str(output), logger, express_rules=True)

            self.assertEqual(logger.statements, [])
            viewer_categories = {item[0] for item in viewer_geometry}
            self.assertIn("Puertas", viewer_categories)
            self.assertIn("Ventanas", viewer_categories)
            self.assertIn("MEP - Agua", viewer_categories)
            self.assertEqual(len(viewer_metadata["zones"]), 8)
            self.assertGreater(len(model.by_type("IfcDoor")), 0)
            self.assertGreater(len(model.by_type("IfcWindow")), 0)
            self.assertEqual(len(model.by_type("IfcSpace")), 8)
            self.assertEqual(len(model.by_type("IfcDistributionSystem")), 5)
            self.assertEqual(len(model.by_type("IfcRelAssignsToGroup")), 5)
            self.assertTrue(all(
                proposal["component_count"] > 0
                and proposal["route_count"] > 0
                and proposal["control_ready"] is False
                for proposal in result["mep_system_proposals"]
            ))
            generated_door = next(
                element for element in model.by_type("IfcDoor")
                if "AUTO_COMPLETION" in ifcopenshell.util.element.get_psets(element)["BIMPro_Source"]["CapaDXF"]
            )
            auto_status = ifcopenshell.util.element.get_psets(
                generated_door,
            )["Pset_BIMPro_AutoGeneration"]
            self.assertEqual(auto_status["Status"], "CONCEPTUAL_PENDING_REVIEW")
            self.assertFalse(auto_status["ControlReady"])

    def test_exports_furniture_catalog_metadata_and_material_without_replacing_dxf_footprint(self):
        with tempfile.TemporaryDirectory() as directory:
            document = ezdxf.new("R2018", setup=True)
            document.units = ezdxf.units.MM
            chair_block = document.blocks.new("SILLA_OFICINA")
            chair_block.add_lwpolyline(
                [(0, 0), (400, 0), (400, 300), (0, 300)],
                close=True,
                dxfattribs={"layer": "0"},
            )
            document.modelspace().add_line(
                (-1000, 0), (2000, 0), dxfattribs={"layer": "A-MUROS"}
            )
            document.modelspace().add_blockref(
                "SILLA_OFICINA", (2000, 1000), dxfattribs={"layer": "0"}
            )
            storeys = default_storeys()
            records = extract_meshes(document, DEFAULT_RULES, storeys)
            chair_record = next(record for record in records if record.category == "Mobiliario")
            self.assertAlmostEqual(
                max(point[0] for point in chair_record.verts) - min(point[0] for point in chair_record.verts),
                0.4,
            )
            output = Path(directory) / "catalogued-furniture.ifc"
            build_ifc(records, storeys, "Furniture test", "Tester", "Test Lab", str(output), twin=False)
            model = ifcopenshell.open(str(output))
            chair = model.by_type("IfcFurnishingElement")[0]
            furniture_pset = next(
                pset for pset in model.by_type("IfcPropertySet")
                if pset.Name == "Pset_BIMPro_Furniture"
            )
            furniture_props = {
                prop.Name: prop.NominalValue.wrappedValue
                for prop in furniture_pset.HasProperties
            }
            material_relation = next(
                relation for relation in model.by_type("IfcRelAssociatesMaterial")
                if chair in relation.RelatedObjects
            )
            logger = json_logger()
            validate(str(output), logger, express_rules=True)

        self.assertEqual(chair.ObjectType, "Silla de oficina ergonómica")
        self.assertEqual(furniture_props["CatalogPredefinedType"], "NOTDEFINED")
        self.assertEqual(furniture_props["CatalogBBoxWidth_m"], 0.6)
        self.assertEqual(material_relation.RelatingMaterial.Name, "Tapizado tela / Metal cromado")
        self.assertEqual(logger.statements, [])

    def test_builds_viewer_with_sensor_and_zone_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            source = make_dxf(directory)
            document = ezdxf.readfile(str(source))
            storeys = default_storeys()
            records = extract_meshes(document, DEFAULT_RULES, storeys)
            geo, meta = build_viewer_payload(records, storeys, [], "Test")
            html = render_viewer_html(geo, meta, "Test")

        self.assertGreater(len(geo), 0)
        self.assertEqual(
            [storey["name"] for storey in meta["storeys"]],
            ["Planta Baja"],
        )
        self.assertIn("Visor BIM Pro", html)
        self.assertIn("THREE.WebGLRenderer", html)
        self.assertIn("function makeSoftwareRenderer()", html)
        self.assertIn("WebGL no disponible · visor 3D de compatibilidad", html)
        self.assertIn('id="facadeColor"', html)
        self.assertIn('id="facadeReset"', html)
        self.assertEqual(len(meta["zones"][0][4]), 4)
        self.assertIn('id="bTour"', html)
        self.assertIn('id="tourControls"', html)
        self.assertIn('id="bTakeoff"', html)
        self.assertIn('id="takeoffDownload"', html)
        self.assertIn("META.elems[u.guid]", html)
        self.assertEqual(meta["takeoff"]["element_count"], len(records))
        self.assertEqual(
            set(meta["elems"]),
            {record.psets["BIMPro_Source"]["GUID"] for record in records},
        )

    def test_takeoff_uses_closed_mesh_volume_and_preserves_material_uncertainty(self):
        vertices = [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        ]
        closed = MeshRec(
            name="Elemento repetido",
            category="Mobiliario",
            ifc_class="IfcFurnishingElement",
            storey="Planta Baja",
            elev=0.0,
            color=(0.2, 0.3, 0.5, 1.0),
            verts=vertices,
            tris=[(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
            psets={
                "BIMPro_Source": {"CapaDXF": "A-MOBILIARIO"},
                "BIMPro_Furniture": {"Material": "Madera"},
            },
            handle="A1",
            is_space=False,
        )
        opened = MeshRec(
            **{
                **closed.__dict__,
                "handle": "A2",
                "tris": closed.tris[:-1],
                "psets": {"BIMPro_Source": {"CapaDXF": "A-MOBILIARIO"}},
            }
        )
        for record in (closed, opened):
            record.psets["BIMPro_Source"]["GUID"] = mesh_guid(record)

        takeoff = build_takeoff([closed, opened])
        first, second = takeoff["items"]

        self.assertNotEqual(first["global_id"], second["global_id"])
        self.assertEqual(takeoff["element_count"], 2)
        self.assertEqual(takeoff["material_specified_count"], 1)
        self.assertAlmostEqual(first["quantities"]["volume_m3"], 1 / 6, places=3)
        self.assertIsNone(second["quantities"]["volume_m3"])
        self.assertEqual(second["material"]["source"], "NOT_SPECIFIED")

    def test_viewer_escapes_json_script_terminators(self):
        payload = "</title><script>alert(1)</script>"
        html = render_viewer_html([], {"name": payload}, payload)

        self.assertIn(r"\u003c/script\u003e", html)
        self.assertNotIn("</script><script>alert(1)</script>", html)
        self.assertIn("&lt;/title&gt;&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_space_corner_views_require_a_valid_room_volume(self):
        room = MeshRec(
            name="Habitación",
            category="Espacios",
            ifc_class="IfcSpace",
            storey="Planta Baja",
            elev=0.0,
            color=(0.45, 0.65, 0.8, 0.85),
            verts=[
                (0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 3.0, 0.0), (0.0, 3.0, 0.0),
                (0.0, 0.0, 2.6), (4.0, 0.0, 2.6), (4.0, 3.0, 2.6), (0.0, 3.0, 2.6),
            ],
            tris=[],
            psets={},
            handle="",
            is_space=True,
        )
        small_room = MeshRec(
            **{
                **room.__dict__,
                "name": "Espacio pequeño",
                "verts": [(x * 0.1, y * 0.1, z) for x, y, z in room.verts],
            }
        )

        views = _space_camera_views(room, 3.0)

        self.assertEqual(len(views), 4)
        self.assertTrue(all(view[0][1] == 4.6 for view in views))
        self.assertEqual(_space_camera_views(small_room, 0.0), [])

    def test_viewer_converts_dxf_axes_and_stacks_storeys(self):
        document = ezdxf.new("R2018", setup=True)
        document.units = ezdxf.units.MM
        modelspace = document.modelspace()
        modelspace.add_text("PLANTA BAJA", dxfattribs={"insert": (0, 1000)})
        modelspace.add_text("PLANTA ALTA", dxfattribs={"insert": (20000, 1000)})
        modelspace.add_line((0, 0), (5000, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((0, 120), (5000, 120), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((20000, 0), (25000, 0), dxfattribs={"layer": "A-MUROS"})
        modelspace.add_line((20000, 120), (25000, 120), dxfattribs={"layer": "A-MUROS"})
        storeys = default_storeys()
        records = extract_meshes(document, DEFAULT_RULES, storeys)
        geo, _ = build_viewer_payload(records, storeys, [], "Two floors")

        def decode_points(level):
            item = next(mesh for mesh in geo if mesh[0] == "Muros" and mesh[1] == level)
            raw = base64.b64decode(item[5])
            values = struct.unpack("<" + "h" * (len(raw) // 2), raw)
            return [tuple(values[index + axis] / 1000 for axis in range(3)) for index in range(0, len(values), 3)]

        lower = decode_points("Planta Baja")
        upper = decode_points("Planta Alta")
        self.assertAlmostEqual(min(point[1] for point in lower), 0.0)
        self.assertAlmostEqual(min(point[1] for point in upper), 3.0)
        self.assertAlmostEqual(max(point[1] for point in lower), 3.0, places=2)
        self.assertAlmostEqual(max(point[1] for point in upper), 6.0, places=2)
        self.assertAlmostEqual(
            (min(point[0] for point in lower) + max(point[0] for point in lower)) / 2,
            (min(point[0] for point in upper) + max(point[0] for point in upper)) / 2,
        )
        self.assertLess(max(abs(point[2]) for point in lower + upper), 0.13)


if __name__ == "__main__":
    unittest.main()
