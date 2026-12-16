import io
import zipfile
import xml.etree.ElementTree as ET

import pytest

from backend.app.modules.digital_twin.domain.bim_twin_v2 import build_bcf, find_collisions


def test_bim_twin_v2_collision_detector_marks_overlap():
    elements = [
        {"global_id": "g1", "entity_type": "IfcWall", "name": "A", "mesh": {"v": [0, 0, 0, 2, 2, 2], "i": []}},
        {"global_id": "g2", "entity_type": "IfcWall", "name": "B", "mesh": {"v": [1, 1, 1, 3, 3, 3], "i": []}},
    ]
    clashes = find_collisions(elements)
    assert clashes == [{
        "a": "g1",
        "b": "g2",
        "title": "A / B",
        "depth": 1.0,
    }]


def test_bim_twin_v2_collision_detector_rejects_invalid_tolerance():
    with pytest.raises(ValueError):
        find_collisions([], tolerance=-0.1)


def test_bim_twin_v2_bcf_is_valid_2_1_xml_zip():
    clashes = [{"a": "g1", "b": "g2", "title": "A<&B", "depth": 0.2}]
    content = build_bcf(clashes, "ana")
    archive = zipfile.ZipFile(io.BytesIO(content))
    names = archive.namelist()
    assert "bcf.version" in names
    assert any(name.endswith("/markup.bcf") for name in names)
    assert any(name.endswith("/viewpoint.bcfv") for name in names)
    for name in names:
        if name.endswith(".bcf") or name.endswith(".bcfv"):
            ET.fromstring(archive.read(name))
