"""Geometría sólida 3D: muros, losas, ejes y niveles; exportable a IFC."""
from dataclasses import dataclass

@dataclass
class Point3D:
    x: float; y: float; z: float

def wall_solid(origin: Point3D, length: float, height: float, thickness: float) -> dict:
    """Caja sólida (8 vértices) — primitiva sólida real, no representación."""
    x0, y0, z0 = origin.x, origin.y, origin.z
    t = thickness / 2
    verts = [(x, y, z) for x in (x0, x0 + length) for y in (y0 - t, y0 + t)
             for z in (z0, z0 + height)]
    faces = [[0,1,3,2],[4,6,7,5],[0,4,5,1],[2,3,7,6],[0,2,6,4],[1,5,7,3]]
    return {"type": "IfcWallStandardCase", "verts": verts, "faces": faces}

def grid_axes(spacing_x: float, spacing_y: float, nx: int, ny: int) -> list[dict]:
    return [{"name": f"A-{i+1}", "dir": "X", "offset": i*spacing_x} for i in range(nx)] +            [{"name": f"1-{i+1}", "dir": "Y", "offset": i*spacing_y} for i in range(ny)]

def levels(base: float, n: int, h_floor: float) -> list[dict]:
    return [{"name": f"N{i}", "elevation": base + i*h_floor} for i in range(n+1)]
