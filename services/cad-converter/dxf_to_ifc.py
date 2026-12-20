from __future__ import annotations

import hashlib
import io
import json
import math
import re
import tempfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable

import ezdxf
import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.geom
from ezdxf.entities import DXFEntity
from ezdxf.layouts import BaseLayout

from dxf_preflight import analyze_dxf_document


SUPPORTED_ENTITY_TYPES = {
    "ARC",
    "CIRCLE",
    "ELLIPSE",
    "HATCH",
    "INSERT",
    "LINE",
    "LWPOLYLINE",
    "MTEXT",
    "POLYLINE",
    "SOLID",
    "SPLINE",
    "TEXT",
    "3DFACE",
}

UNIT_TO_METERS = {
    1: 0.0254,
    2: 0.3048,
    3: 0.0000254,
    4: 0.001,
    5: 0.01,
    6: 1.0,
    8: 0.000001,
    9: 0.000000001,
    10: 1000.0,
    11: 1609.344,
}

UNIT_NAMES = {
    1: "INCH",
    2: "FOOT",
    3: "MILE",
    4: "MILLIMETRE",
    5: "CENTIMETRE",
    6: "METRE",
    8: "MICROMETRE",
    9: "NANOMETRE",
    10: "KILOMETRE",
    11: "MILE",
}


@dataclass(frozen=True)
class ConversionOptions:
    wall_height_m: float = 3.0
    wall_thickness_m: float = 0.15
    door_height_m: float = 2.1
    window_height_m: float = 1.5
    furnishing_height_m: float = 0.6
    stair_height_m: float = 0.18
    proxy_height_m: float = 0.05
    flatten_tolerance_m: float = 0.01


@dataclass(frozen=True)
class Candidate:
    entity: DXFEntity
    entity_type: str
    ifc_type: str
    layer: str
    confidence: float
    points: tuple[tuple[float, float, float], ...]
    closed: bool
    height_m: float
    thickness_m: float
    level_key: str
    base_elevation_m: float


def _safe_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._-")
    return value[:80] or "plan"


def _layer_kind(layer: str) -> tuple[str, float]:
    normalized = re.sub(r"[^A-Z0-9]+", " ", layer.upper())
    if any(token in normalized for token in ("MURO", "WALL")):
        return "IfcWall", 0.95
    if any(token in normalized for token in ("PUERTA", "DOOR")):
        return "IfcDoor", 0.9
    if any(token in normalized for token in ("VENTANA", "WINDOW")):
        return "IfcWindow", 0.9
    if any(token in normalized for token in ("ESCALERA", "STAIR")):
        return "IfcStairFlight", 0.85
    if any(token in normalized for token in ("MOBILIARIO", "FURNITURE", "CAMA", "SILLA", "SOFA", "LAVABO", "INODORO")):
        return "IfcFurnishingElement", 0.82
    if any(token in normalized for token in ("POLIGONO", "AREA", "ESPACIO", "ROOM", "SPACE")):
        return "IfcSpace", 0.72
    if any(token in normalized for token in ("BARDA", "COLUMN", "COLUMNA", "PILAR")):
        return "IfcColumn", 0.78
    return "IfcBuildingElementProxy", 0.45


def _level_elevation_overrides(doc: ezdxf.document.Drawing) -> dict[int, float]:
    overrides = {}
    marker_pattern = re.compile(
        r"\bBIM_LEVEL_ELEVATION\s*:\s*0*(\d+)\s*=\s*([-+]?\d+(?:[.,]\d+)?)",
        re.IGNORECASE,
    )
    for entity in doc.modelspace().query("TEXT MTEXT"):
        text = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
        match = marker_pattern.search(text)
        if not match:
            continue
        level = int(match.group(1))
        elevation = float(match.group(2).replace(",", "."))
        if level < 1 or not math.isfinite(elevation):
            raise ValueError("La metadata de elevación de niveles del DXF no es válida.")
        if level in overrides and not math.isclose(overrides[level], elevation, abs_tol=1e-6):
            raise ValueError(f"El DXF declara elevaciones contradictorias para el nivel {level}.")
        overrides[level] = elevation
    ordered = sorted(overrides.items())
    if any(
        current_elevation <= previous_elevation
        for (_, previous_elevation), (_, current_elevation) in zip(ordered, ordered[1:])
    ):
        raise ValueError("Las elevaciones IFC de los niveles deben aumentar estrictamente.")
    return overrides


def _layer_level(
    layer: str,
    elevation_overrides: dict[int, float] | None = None,
) -> tuple[str, float] | None:
    normalized = re.sub(r"[^A-Z0-9]+", " ", layer.upper())
    match = re.search(r"\b(?:NIVEL|PISO|LEVEL)\s*0*(\d+)\b", normalized)
    if not match:
        return None
    number = int(match.group(1))
    if number < 1:
        return None
    elevation = (elevation_overrides or {}).get(number, (number - 1) * 3.2)
    return ("Planta Baja" if number == 1 else f"Planta {number}", elevation)


def _is_annotation_layer(layer: str) -> bool:
    tokens = set(re.sub(r"[^A-Z0-9]+", " ", layer.upper()).split())
    return bool(tokens & {
        "COTA", "COTAS", "DIM", "DIMS", "DIMENSION", "DIMENSIONS",
        "TEXT", "TEXTO", "TEXTOS", "ANNO", "ANNOTATION", "ANNOTATIONS",
        "EJE", "EJES", "GRID", "GRIDS", "NOTA", "NOTAS", "TITLE", "MARCO", "SELLO",
    })


def _entity_height(ifc_type: str, options: ConversionOptions) -> float:
    return {
        "IfcWall": options.wall_height_m,
        "IfcDoor": options.door_height_m,
        "IfcWindow": options.window_height_m,
        "IfcStairFlight": options.stair_height_m,
        "IfcFurnishingElement": options.furnishing_height_m,
        "IfcSpace": options.wall_height_m,
        "IfcColumn": options.wall_height_m,
    }.get(ifc_type, options.proxy_height_m)


def _entity_thickness(ifc_type: str, options: ConversionOptions) -> float:
    return {
        "IfcWall": options.wall_thickness_m,
        "IfcDoor": 0.05,
        "IfcWindow": 0.04,
        "IfcStairFlight": 0.12,
        "IfcFurnishingElement": 0.08,
        "IfcSpace": 0.01,
        "IfcColumn": 0.20,
    }.get(ifc_type, options.proxy_height_m)


def _point(point: object) -> tuple[float, float, float]:
    if hasattr(point, "x"):
        return float(point.x), float(point.y), float(point.z)
    values = tuple(float(value) for value in point)
    return values[0], values[1], values[2] if len(values) > 2 else 0.0


def _flatten_entity(entity: DXFEntity, tolerance: float) -> tuple[tuple[float, float, float], ...]:
    dxftype = entity.dxftype()
    if dxftype == "LINE":
        return _point(entity.dxf.start), _point(entity.dxf.end)
    if dxftype == "LWPOLYLINE":
        points = tuple((float(x), float(y), float(entity.dxf.elevation or 0.0)) for x, y in entity.get_points("xy"))
        if entity.closed and points and points[0] != points[-1]:
            points += (points[0],)
        return points
    if dxftype == "POLYLINE":
        points = tuple(_point(vertex.dxf.location) for vertex in entity.vertices)
        if entity.is_closed and points and points[0] != points[-1]:
            points += (points[0],)
        return points
    if dxftype in {"CIRCLE", "ARC"}:
        try:
            return tuple(_point(point) for point in entity.flattening(tolerance))
        except (AttributeError, TypeError):
            center = _point(entity.dxf.center)
            radius = float(entity.dxf.radius)
            start = math.radians(float(entity.dxf.start_angle or 0)) if dxftype == "ARC" else 0.0
            end = math.radians(float(entity.dxf.end_angle or 360)) if dxftype == "ARC" else math.tau
            if end <= start:
                end += math.tau
            steps = max(8, min(128, int((end - start) / 0.08)))
            return tuple(
                (center[0] + radius * math.cos(start + (end - start) * i / steps),
                 center[1] + radius * math.sin(start + (end - start) * i / steps),
                 center[2])
                for i in range(steps + 1)
            )
    if dxftype == "ELLIPSE":
        try:
            return tuple(_point(point) for point in entity.flattening(distance=tolerance))
        except (AttributeError, TypeError):
            center = _point(entity.dxf.center)
            major = _point(entity.dxf.major_axis)
            ratio = float(entity.dxf.ratio)
            start = float(entity.dxf.start_param)
            end = float(entity.dxf.end_param)
            steps = 64
            return tuple(
                (
                    center[0] + major[0] * math.cos(start + (end - start) * i / steps) + (-major[1] * ratio) * math.sin(start + (end - start) * i / steps),
                    center[1] + major[1] * math.cos(start + (end - start) * i / steps) + (major[0] * ratio) * math.sin(start + (end - start) * i / steps),
                    center[2],
                )
                for i in range(steps + 1)
            )
    if dxftype == "SPLINE":
        try:
            return tuple(_point(point) for point in entity.flattening(distance=tolerance))
        except (AttributeError, TypeError):
            return tuple(_point(point) for point in entity.approximate(segments=32))
    if dxftype in {"SOLID", "3DFACE"}:
        points = tuple(_point(entity.dxf.get(name)) for name in ("vtx0", "vtx1", "vtx2", "vtx3") if entity.dxf.has(name))
        if len(points) == 3:
            points += (points[0],)
        elif len(points) == 4 and points[0] != points[-1]:
            points += (points[0],)
        return points
    if dxftype == "HATCH":
        paths = []
        try:
            for path in entity.paths.rendering_paths():
                paths.extend(_point(point) for point in path.flattening(distance=tolerance))
        except (AttributeError, TypeError):
            pass
        return tuple(paths)
    if dxftype == "INSERT":
        try:
            from ezdxf.bbox import extents
            box = extents([entity])
            if box.has_data:
                minimum = _point(box.extmin)
                maximum = _point(box.extmax)
                return (
                    minimum,
                    (maximum[0], minimum[1], minimum[2]),
                    maximum,
                    (minimum[0], maximum[1], minimum[2]),
                    minimum,
                )
        except (ImportError, ValueError):
            pass
    return ()


def _candidate(
    entity: DXFEntity,
    scale: float,
    options: ConversionOptions,
    level_markers: tuple[tuple[float, str, float], ...],
    elevation_overrides: dict[int, float] | None = None,
) -> Candidate | None:
    if entity.dxftype() not in SUPPORTED_ENTITY_TYPES:
        return None
    layer = str(entity.dxf.get("layer", "0"))
    ifc_type, confidence = _layer_kind(layer)
    points = tuple(
        (x * scale, y * scale, z * scale)
        for x, y, z in _flatten_entity(entity, options.flatten_tolerance_m / max(scale, 1e-9))
    )
    if len(points) < 2:
        return None
    closed = points[0] == points[-1] or entity.dxftype() in {"CIRCLE", "ELLIPSE"}
    center = _centroid(points)
    level_key, base_elevation_m = "Level 0", 0.0
    layer_level = _layer_level(layer, elevation_overrides)
    if layer_level is not None:
        level_key, base_elevation_m = layer_level
    elif level_markers:
        _, level_key, base_elevation_m = min(
            level_markers,
            key=lambda marker: abs(marker[0] - center[0]),
        )
    return Candidate(
        entity=entity,
        entity_type=entity.dxftype(),
        ifc_type=ifc_type,
        layer=layer,
        confidence=confidence,
        points=points,
        closed=closed,
        height_m=_entity_height(ifc_type, options),
        thickness_m=_entity_thickness(ifc_type, options),
        level_key=level_key,
        base_elevation_m=base_elevation_m,
    )


def _level_markers(
    doc: ezdxf.document.Drawing,
    scale: float,
    elevation_overrides: dict[int, float] | None = None,
) -> tuple[tuple[float, str, float], ...]:
    markers: list[tuple[float, str, float]] = []
    seen_layer_levels: set[tuple[str, float]] = set()
    layer_names = {layer.dxf.name for layer in doc.layers}
    layer_names.update(
        str(entity.dxf.get("layer", "0")) for entity in doc.modelspace()
    )
    for layer_name in layer_names:
        layer_level = _layer_level(layer_name, elevation_overrides)
        if layer_level is not None and layer_level not in seen_layer_levels:
            markers.append((0.0, *layer_level))
            seen_layer_levels.add(layer_level)
    for entity in doc.modelspace().query("TEXT MTEXT"):
        text = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
        normalized = re.sub(r"[^A-Z0-9]+", " ", text.upper())
        if "PLANTA BAJA" in normalized:
            markers.append((float(entity.dxf.insert.x) * scale, "Planta Baja", (elevation_overrides or {}).get(1, 0.0)))
        elif "PLANTA ALTA" in normalized:
            markers.append((float(entity.dxf.insert.x) * scale, "Planta Alta", (elevation_overrides or {}).get(2, 3.2)))
        elif match := re.search(r"PLANTA\s*(\d+)", normalized):
            level = int(match.group(1))
            elevation = (elevation_overrides or {}).get(level, (level - 1) * 3.2)
            markers.append((float(entity.dxf.insert.x) * scale, f"Planta {level}", elevation))
    return tuple(sorted(markers))


def _length(points: tuple[tuple[float, float, float], ...]) -> float:
    if len(points) < 2:
        return 0.0
    return math.hypot(points[-1][0] - points[0][0], points[-1][1] - points[0][1])


def _centroid(points: Iterable[tuple[float, float, float]]) -> tuple[float, float, float]:
    values = tuple(points)
    return tuple(sum(point[index] for point in values) / len(values) for index in range(3))  # type: ignore[return-value]


def _line_direction(points: tuple[tuple[float, float, float], ...]) -> tuple[float, float, float]:
    start, end = points[0], points[-1]
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return 1.0, 0.0, 0.0
    return dx / length, dy / length, 0.0


def _create_context(ifc: ifcopenshell.file):
    origin = ifc.create_entity("IfcAxis2Placement3D", Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)))
    context = ifc.create_entity(
        "IfcGeometricRepresentationContext",
        ContextIdentifier="Model",
        ContextType="Model",
        CoordinateSpaceDimension=3,
        Precision=1e-6,
        WorldCoordinateSystem=origin,
        TrueNorth=ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 1.0, 0.0)),
    )
    subcontext = ifc.create_entity(
        "IfcGeometricRepresentationSubContext",
        ContextIdentifier="Body",
        ContextType="Model",
        ParentContext=context,
        TargetScale=1.0,
        TargetView="MODEL_VIEW",
    )
    return context, subcontext


def _create_units(ifc: ifcopenshell.file):
    units = [
        ifc.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE"),
        ifc.create_entity("IfcSIUnit", UnitType="AREAUNIT", Name="SQUARE_METRE"),
        ifc.create_entity("IfcSIUnit", UnitType="VOLUMEUNIT", Name="CUBIC_METRE"),
        ifc.create_entity("IfcSIUnit", UnitType="PLANEANGLEUNIT", Name="RADIAN"),
    ]
    return ifc.create_entity("IfcUnitAssignment", Units=units)


def _create_placement(ifc: ifcopenshell.file, location: tuple[float, float, float], direction: tuple[float, float, float] | None = None):
    axis = ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    ref_direction = ifc.create_entity("IfcDirection", DirectionRatios=direction or (1.0, 0.0, 0.0))
    return ifc.create_entity(
        "IfcLocalPlacement",
        PlacementRelTo=None,
        RelativePlacement=ifc.create_entity(
            "IfcAxis2Placement3D",
            Location=ifc.create_entity("IfcCartesianPoint", Coordinates=location),
            Axis=axis,
            RefDirection=ref_direction,
        ),
    )


def _create_extruded_shape(
    ifc: ifcopenshell.file,
    candidate: Candidate,
    context: object,
):
    points = candidate.points
    if candidate.closed and len(points) >= 4:
        polygon = points[:-1] if points[0] == points[-1] else points
        area = abs(sum(
            polygon[i][0] * polygon[(i + 1) % len(polygon)][1]
            - polygon[(i + 1) % len(polygon)][0] * polygon[i][1]
            for i in range(len(polygon))
        )) / 2.0
        if area <= 1e-7:
            minimum = (min(point[0] for point in points), min(point[1] for point in points))
            maximum = (max(point[0] for point in points), max(point[1] for point in points))
            if maximum[0] - minimum[0] <= 1e-6 or maximum[1] - minimum[1] <= 1e-6:
                return None
            polygon = (
                (minimum[0], minimum[1], 0.0),
                (maximum[0], minimum[1], 0.0),
                (maximum[0], maximum[1], 0.0),
                (minimum[0], maximum[1], 0.0),
                (minimum[0], minimum[1], 0.0),
            )
        center = _centroid(polygon)
        profile_points = [
            ifc.create_entity("IfcCartesianPoint", Coordinates=(x - center[0], y - center[1]))
            for x, y, _ in polygon[:-1]
        ]
        profile = ifc.create_entity(
            "IfcArbitraryClosedProfileDef",
            ProfileType="AREA",
            ProfileName=f"{candidate.ifc_type} profile",
            OuterCurve=ifc.create_entity("IfcPolyline", Points=profile_points),
        )
        location = (center[0], center[1], candidate.base_elevation_m)
        placement = _create_placement(ifc, location)
    else:
        length = _length(points)
        if length <= 1e-6:
            return None
        direction = _line_direction(points)
        profile = ifc.create_entity(
            "IfcRectangleProfileDef",
            ProfileType="AREA",
            ProfileName=f"{candidate.ifc_type} profile",
            Position=ifc.create_entity(
                "IfcAxis2Placement2D",
                Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0)),
            ),
            XDim=candidate.thickness_m,
            YDim=length,
        )
        location = (_centroid(points)[0], _centroid(points)[1], candidate.base_elevation_m)
        placement = _create_placement(ifc, location, direction)

    solid = ifc.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=ifc.create_entity(
            "IfcAxis2Placement3D",
            Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)),
            Axis=ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
            RefDirection=ifc.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0)),
        ),
        ExtrudedDirection=ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=candidate.height_m,
    )
    shape = ifc.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=context,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return ifc.create_entity(
        "IfcProductDefinitionShape",
        Name=f"{candidate.ifc_type} geometry",
        Description="Generated from DXF geometry; review required",
        Representations=[shape],
    )


def _create_slab(
    ifc: ifcopenshell.file,
    context: object,
    level_key: str,
    elevation_m: float,
    candidates: list[Candidate],
):
    points = [point for candidate in candidates for point in candidate.points]
    if not points:
        return None
    minimum_x = min(point[0] for point in points)
    maximum_x = max(point[0] for point in points)
    minimum_y = min(point[1] for point in points)
    maximum_y = max(point[1] for point in points)
    width = max(maximum_x - minimum_x + 1.0, 1.0)
    depth = max(maximum_y - minimum_y + 1.0, 1.0)
    center = ((minimum_x + maximum_x) / 2.0, (minimum_y + maximum_y) / 2.0)
    profile = ifc.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        ProfileName=f"{level_key} slab",
        Position=ifc.create_entity(
            "IfcAxis2Placement2D",
            Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0)),
        ),
        XDim=width,
        YDim=depth,
    )
    solid = ifc.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=ifc.create_entity(
            "IfcAxis2Placement3D",
            Location=ifc.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)),
            Axis=ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
            RefDirection=ifc.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0)),
        ),
        ExtrudedDirection=ifc.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0)),
        Depth=0.15,
    )
    representation = ifc.create_entity(
        "IfcProductDefinitionShape",
        Name=f"{level_key} slab geometry",
        Description="Automated floor slab",
        Representations=[
            ifc.create_entity(
                "IfcShapeRepresentation",
                ContextOfItems=context,
                RepresentationIdentifier="Body",
                RepresentationType="SweptSolid",
                Items=[solid],
            )
        ],
    )
    return ifc.create_entity(
        "IfcSlab",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name=f"{level_key} slab",
        Description="Automated floor slab; review required",
        ObjectType="FLOOR",
        ObjectPlacement=_create_placement(ifc, (center[0], center[1], elevation_m - 0.15)),
        Representation=representation,
        PredefinedType="FLOOR",
    )


def _create_properties(ifc: ifcopenshell.file, entity: object, candidate: Candidate, source_sha256: str, units_name: str):
    properties = [
        ifc.create_entity("IfcPropertySingleValue", Name="SourceFilename", NominalValue=ifc.create_entity("IfcText", "DXF source")),
        ifc.create_entity("IfcPropertySingleValue", Name="SourceSHA256", NominalValue=ifc.create_entity("IfcText", source_sha256)),
        ifc.create_entity("IfcPropertySingleValue", Name="SourceUnits", NominalValue=ifc.create_entity("IfcText", units_name)),
        ifc.create_entity("IfcPropertySingleValue", Name="DXFLayer", NominalValue=ifc.create_entity("IfcText", candidate.layer)),
        ifc.create_entity("IfcPropertySingleValue", Name="DXFEntity", NominalValue=ifc.create_entity("IfcText", candidate.entity_type)),
        ifc.create_entity("IfcPropertySingleValue", Name="InferenceConfidence", NominalValue=ifc.create_entity("IfcReal", candidate.confidence)),
        ifc.create_entity("IfcPropertySingleValue", Name="ReviewStatus", NominalValue=ifc.create_entity("IfcLabel", "REVIEW_REQUIRED")),
    ]
    pset = ifc.create_entity(
        "IfcPropertySet",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name="Pset_DXFConversion",
        Description="Automated conversion provenance",
        HasProperties=properties,
    )
    return ifc.create_entity(
        "IfcRelDefinesByProperties",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name="DXF conversion properties",
        Description=None,
        RelatedObjects=[entity],
        RelatingPropertyDefinition=pset,
    )


def convert_dxf_to_ifc(content: bytes, filename: str, options: ConversionOptions | None = None) -> tuple[bytes, dict]:
    options = options or ConversionOptions()
    source_sha256 = hashlib.sha256(content).hexdigest()
    try:
        with tempfile.TemporaryDirectory(prefix="dxf-ifc-") as directory:
            temporary = io.open(f"{directory}/source.dxf", "wb")
            try:
                temporary.write(content)
            finally:
                temporary.close()
            doc = ezdxf.readfile(f"{directory}/source.dxf")
    except (OSError, ezdxf.DXFError) as exc:
        raise ValueError("El DXF no es válido.") from exc

    units_code = int(doc.header.get("$INSUNITS", 0) or 0)
    scale = UNIT_TO_METERS.get(units_code)
    if scale is None:
        raise ValueError("El DXF no declara unidades compatibles; configure $INSUNITS.")
    preflight_report = analyze_dxf_document(doc, filename, content)
    if preflight_report["unit_analysis"]["status"] == "NEEDS_REVIEW":
        raise ValueError(
            "La unidad declarada contradice la evidencia del DXF; confirme la escala en BIM Pro."
        )

    modelspace: BaseLayout = doc.modelspace()
    elevation_overrides = _level_elevation_overrides(doc)
    level_markers = _level_markers(doc, scale, elevation_overrides)
    annotation_entities = [
        entity for entity in modelspace
        if _is_annotation_layer(str(entity.dxf.get("layer", "0")))
    ]
    candidates = [
        candidate
        for entity in modelspace
        if not _is_annotation_layer(str(entity.dxf.get("layer", "0")))
        if (candidate := _candidate(entity, scale, options, level_markers, elevation_overrides)) is not None
    ]
    unsupported = sorted({entity.dxftype() for entity in modelspace if entity.dxftype() not in SUPPORTED_ENTITY_TYPES})

    ifc = ifcopenshell.file(schema="IFC4")
    context, body_context = _create_context(ifc)
    units = _create_units(ifc)
    project = ifc.create_entity(
        "IfcProject",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name=_safe_name(PurePosixPath(filename).stem),
        Description="Automated DXF-to-IFC draft; requires professional review",
        ObjectType=None,
        LongName=None,
        Phase="DRAFT",
        RepresentationContexts=[context],
        UnitsInContext=units,
    )
    site = ifc.create_entity(
        "IfcSite",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name="Imported DXF Site",
        ObjectPlacement=_create_placement(ifc, (0.0, 0.0, 0.0)),
        Representation=None,
        LongName=None,
        CompositionType="ELEMENT",
    )
    building = ifc.create_entity(
        "IfcBuilding",
        GlobalId=ifcopenshell.guid.new(),
        OwnerHistory=None,
        Name="Imported DXF Building",
        ObjectPlacement=_create_placement(ifc, (0.0, 0.0, 0.0)),
        Representation=None,
        LongName=None,
        CompositionType="ELEMENT",
    )
    level_keys = list(dict.fromkeys(marker[1] for marker in level_markers)) or ["Level 0"]
    level_elevations = {
        marker[1]: marker[2]
        for marker in level_markers
    } or {"Level 0": 0.0}
    storeys = {
        level_key: ifc.create_entity(
            "IfcBuildingStorey",
            GlobalId=ifcopenshell.guid.new(),
            OwnerHistory=None,
            Name=level_key,
            ObjectPlacement=_create_placement(ifc, (0.0, 0.0, level_elevations[level_key])),
            Representation=None,
            LongName=None,
            CompositionType="ELEMENT",
            Elevation=level_elevations[level_key],
        )
        for level_key in level_keys
    }
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), OwnerHistory=None, Name=None, Description=None, RelatingObject=project, RelatedObjects=[site])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), OwnerHistory=None, Name=None, Description=None, RelatingObject=site, RelatedObjects=[building])
    ifc.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), OwnerHistory=None, Name=None, Description=None, RelatingObject=building, RelatedObjects=list(storeys.values()))

    elements = []
    elements_by_level: dict[str, list[object]] = {level_key: [] for level_key in level_keys}
    geometry_validation_failures = 0
    inferred_counts: dict[str, int] = {}
    for index, candidate in enumerate(candidates, start=1):
        representation = _create_extruded_shape(ifc, candidate, body_context)
        if representation is None:
            continue
        entity = ifc.create_entity(
            candidate.ifc_type,
            GlobalId=ifcopenshell.guid.new(),
            OwnerHistory=None,
            Name=f"{candidate.layer} {index}",
            Description=f"Automated {candidate.entity_type} inference",
            ObjectType=candidate.entity_type,
            ObjectPlacement=_create_placement(ifc, _centroid(candidate.points)),
            Representation=representation,
        )
        try:
            shape = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), entity)
            if not shape.geometry.verts:
                raise RuntimeError("empty geometry")
        except RuntimeError:
            geometry_validation_failures += 1
            ifc.remove(entity)
            continue
        elements.append(entity)
        elements_by_level.setdefault(candidate.level_key, []).append(entity)
        inferred_counts[candidate.ifc_type] = inferred_counts.get(candidate.ifc_type, 0) + 1
        _create_properties(ifc, entity, candidate, source_sha256, f"unit_code_{units_code}")

    for level_key, level_elements in elements_by_level.items():
        slab = _create_slab(ifc, body_context, level_key, level_elevations.get(level_key, 0.0), [
            candidate for candidate in candidates if candidate.level_key == level_key
        ])
        if slab is not None:
            level_elements.append(slab)
            elements.append(slab)
        ifc.create_entity(
            "IfcRelContainedInSpatialStructure",
            GlobalId=ifcopenshell.guid.new(),
            OwnerHistory=None,
            Name=None,
            Description=None,
            RelatedElements=level_elements,
            RelatingStructure=storeys[level_key],
        )

    with tempfile.TemporaryDirectory(prefix="ifc-output-") as directory:
        output_path = f"{directory}/model.ifc"
        ifc.write(output_path)
        with io.open(output_path, "rb") as output_file:
            output = output_file.read()
        parsed = ifcopenshell.open(output_path)
    if parsed.schema != "IFC4" or not parsed.by_type("IfcProject"):
        raise ValueError("La generación IFC no pasó la validación estructural.")

    report = {
        "status": "DRAFT",
        "quality": (
            "NEEDS_REVIEW"
            if preflight_report["status"] == "NEEDS_REVIEW"
            else "REVIEW_REQUIRED"
        ),
        "source_filename": filename,
        "source_sha256": source_sha256,
        "preflight": preflight_report,
        "source_dxf_version": doc.dxfversion,
        "source_units_code": units_code,
        "source_units": UNIT_NAMES.get(units_code, f"UNIT_CODE_{units_code}"),
        "levels": [
            {"name": level_key, "elevation_m": level_elevations[level_key]}
            for level_key in level_keys
        ],
        "source_entity_count": len(modelspace),
        "excluded_annotation_entity_count": len(annotation_entities),
        "converted_entity_count": len(elements),
        "geometry_validation_failures": geometry_validation_failures,
        "inferred_counts": inferred_counts,
        "unsupported_entity_types": unsupported,
        "warnings": [
            "La conversión infiere geometría BIM desde capas y entidades 2D.",
            "Las alturas, espesores y tipos semánticos requieren validación profesional.",
            "No sustituye modelado coordinado ni revisión normativa.",
        ],
        "ifc_schema": parsed.schema,
        "ifc_entity_count": len(parsed.by_type("IfcRoot")),
    }
    report["quality_gate"] = {
        "state": "BORRADOR" if geometry_validation_failures or preflight_report["status"] == "NEEDS_REVIEW" else "LISTO_PARA_REVISION",
        "pending_count": len(geometry_validation_failures),
        "requires_professional_review": True,
        "control_ready": False,
    }
    return output, report
