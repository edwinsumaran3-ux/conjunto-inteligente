from __future__ import annotations

import io
import json
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def extract_ifc_elements(content: bytes, filename: str) -> list[dict]:
    if not content:
        raise ValueError("IFC vacío")
    if len(content) > 200 * 1024 * 1024:
        raise ValueError("IFC supera el límite de 200 MB")
    try:
        import ifcopenshell
        import ifcopenshell.geom
        import ifcopenshell.util.element
    except ImportError as exc:
        raise ValueError("IfcOpenShell no está disponible") from exc

    suffix = Path(filename or "model.ifc").suffix or ".ifc"
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=suffix) as temp:
        temp.write(content)
        temp.flush()
        model = ifcopenshell.open(temp.name)

    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    elements = []
    for entity in model.by_type("IfcElement"):
        if entity.is_a("IfcOpeningElement") or not getattr(entity, "Representation", None):
            continue
        try:
            shape = ifcopenshell.geom.create_shape(settings, entity).geometry
        except RuntimeError:
            continue
        container = ifcopenshell.util.element.get_container(entity)
        level_name = container.Name if container and getattr(container, "Name", None) else ""
        elements.append({
            "global_id": str(entity.GlobalId),
            "entity_type": entity.is_a(),
            "name": str(getattr(entity, "Name", None) or ""),
            "level_name": str(level_name),
            "psets": ifcopenshell.util.element.get_psets(entity),
            "mesh": {"v": list(shape.verts), "i": list(shape.faces)},
        })
    if not elements:
        raise ValueError("El IFC no contiene geometría de elementos exportable")
    return elements


def find_collisions(elements: Iterable[dict], tolerance: float = 0.01) -> list[dict]:
    tolerance = float(tolerance)
    if tolerance < 0:
        raise ValueError("tolerance debe ser >= 0")
    boxes = []
    for element in elements:
        vertices = element["mesh"]["v"]
        if len(vertices) % 3:
            raise ValueError("malla inválida")
        low = [min(vertices[index::3]) for index in range(3)]
        high = [max(vertices[index::3]) for index in range(3)]
        boxes.append((element, low, high))
    boxes.sort(key=lambda item: item[1][0])
    clashes = []
    for index, (first, first_low, first_high) in enumerate(boxes):
        for second, second_low, second_high in boxes[index + 1:]:
            if second_low[0] > first_high[0] - tolerance:
                break
            depth = min(
                min(first_high[axis], second_high[axis]) - max(first_low[axis], second_low[axis])
                for axis in range(3)
            )
            if depth > tolerance:
                clashes.append({
                    "a": first["global_id"],
                    "b": second["global_id"],
                    "title": f'{first["name"] or first["entity_type"]} / {second["name"] or second["entity_type"]}',
                    "depth": round(float(depth), 3),
                })
            if len(clashes) >= 500:
                return clashes
    return clashes


def xml_bytes(element: ET.Element) -> bytes:
    return ET.tostring(element, encoding="utf-8", xml_declaration=True)


def build_bcf(clashes: Iterable[dict], author: str) -> bytes:
    now = datetime.now(timezone.utc).isoformat()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "bcf.version",
            '<?xml version="1.0" encoding="utf-8"?><Version VersionId="2.1"><DetailedVersion>2.1</DetailedVersion></Version>',
        )
        for clash in clashes:
            topic_guid = str(uuid.uuid5(uuid.NAMESPACE_OID, clash["a"] + clash["b"]))
            viewpoint_guid = str(uuid.uuid5(uuid.NAMESPACE_OID, topic_guid))
            markup = ET.Element("Markup")
            topic = ET.SubElement(markup, "Topic", Guid=topic_guid, TopicType="Clash", TopicStatus="Open")
            for key, value in (("Title", clash["title"]), ("CreationDate", now), ("CreationAuthor", author)):
                ET.SubElement(topic, key).text = value
            ET.SubElement(markup, "Viewpoints", Guid=viewpoint_guid)

            viewpoint = ET.Element("VisualizationInfo", Guid=viewpoint_guid)
            components = ET.SubElement(viewpoint, "Components")
            selection = ET.SubElement(components, "Selection")
            for global_id in (clash["a"], clash["b"]):
                ET.SubElement(selection, "Component", IfcGuid=global_id)
            ET.SubElement(components, "Visibility", DefaultVisibility="true")

            archive.writestr(f"{topic_guid}/markup.bcf", xml_bytes(markup))
            archive.writestr(f"{topic_guid}/viewpoint.bcfv", xml_bytes(viewpoint))
    return output.getvalue()
