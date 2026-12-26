import pytest

import dxf_to_bim_pro as bim


def _box_with_mixed_winding(x: float):
    """Caja 0,3 × 0,3 × 2,65 como la forman seis 3DFACE con giros mezclados."""
    corners = [(x + dx, dy, dz) for dz in (0.0, 2.65) for dy in (0.0, 0.3) for dx in (0.0, 0.3)]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    verts, tris = [], []
    for number, face in enumerate(faces):
        if number % 2:
            face = face[::-1]
        start = len(verts)
        verts.extend(corners[i] for i in face)
        tris.extend([(start, start + 1, start + 2), (start, start + 2, start + 3)])
    return bim.MeshRec(
        name="Columna", handle="1", ifc_class="IfcColumn", category="Columnas",
        storey="Planta Baja", elev=0.0, color=(0.5, 0.5, 0.5, 0.0), verts=verts, tris=tris, psets={},
    )


@pytest.mark.parametrize("x", [0.0, 13.5, -40.0])
def test_volume_does_not_depend_on_face_winding_or_position(x):
    record = _box_with_mixed_winding(x)

    bim._orient_closed_shells(record)

    assert bim.metrics(record)[1] == pytest.approx(0.2385)
