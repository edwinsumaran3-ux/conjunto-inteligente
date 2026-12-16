"""MEP coordination: geometric conflict detection between risers and structural elements."""
from __future__ import annotations
from shapely.geometry import box
from ..schemas import GridSpec, MEPRiser, MEPConflict, grid_element_id


def detect_conflicts(risers: list[MEPRiser], grid: GridSpec,
                     column_section_m: float = 0.40) -> list[MEPConflict]:
    """Axis-aligned overlap of riser envelopes vs column footprints.

    Returns conflicts when overlap area > 0; beam corridor check is delegated
    to the CAD exporter via layer separation (STR-BEAM vs MEP-*).
    """
    conflicts: list[MEPConflict] = []
    half = column_section_m / 2.0
    for ix in range(grid.nx):
        for iy in range(grid.ny):
            cx, cy = ix * grid.dx_m, iy * grid.dy_m
            col = box(cx - half, cy - half, cx + half, cy + half)
            for r in risers:
                ris = box(r.x_m - r.width_m/2, r.y_m - r.depth_m/2,
                          r.x_m + r.width_m/2, r.y_m + r.depth_m/2)
                inter = col.intersection(ris)
                if not inter.is_empty and inter.area > 1e-6:
                    conflicts.append(MEPConflict(
                        riser_id=r.id, element_id=grid_element_id(ix, iy),
                        overlap_area_m2=round(inter.area, 3)))
    return conflicts
