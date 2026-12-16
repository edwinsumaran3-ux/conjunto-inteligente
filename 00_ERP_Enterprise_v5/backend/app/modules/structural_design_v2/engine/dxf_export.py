"""DXF plan generation (ezdxf, R2018), layers, dimensions, blocks, DRAFT watermark."""
from __future__ import annotations
import io
import ezdxf
from ezdxf import colors
from ezdxf.math import Vec2
from ..schemas import EngineeringReport, GridSpec, MEPRiser, parse_grid_element_id


DRAFT_WATERMARK = "DRAFT - NO CONSTRUIR / NO PERMISO"


def _grid_axis_label(index: int) -> str:
    label = ""
    while index >= 0:
        index, remainder = divmod(index, 26)
        label = chr(65 + remainder) + label
        index -= 1
    return label


LAYER_DEFS = {
    "STR-GRID":   {"color": colors.WHITE,  "linetype": "CENTER",   "lw": 13},
    "STR-COL":    {"color": colors.YELLOW, "linetype": "CONTINUOUS", "lw": 35},
    "STR-BEAM":   {"color": colors.CYAN,   "linetype": "CONTINUOUS", "lw": 50},
    "STR-FOOT":   {"color": colors.GREEN,  "linetype": "CONTINUOUS", "lw": 25},
    "STR-REBAR":  {"color": colors.RED,    "linetype": "DASHED",   "lw": 13},
    "STR-DIM":    {"color": colors.GRAY,   "linetype": "CONTINUOUS", "lw": 9},
    "STR-TEXT":   {"color": colors.WHITE,  "linetype": "CONTINUOUS", "lw": 9},
    "MEP-RISER":  {"color": colors.MAGENTA,"linetype": "CONTINUOUS", "lw": 35},
    "ANN-WATERMARK": {"color": colors.RED, "linetype": "CONTINUOUS", "lw": 70},
}


def _setup_doc() -> ezdxf.EzDxfNamespace:
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 6            # meters
    doc.header["$MEASUREMENT"] = 1
    for name, props in LAYER_DEFS.items():
        layer = doc.layers.add(name)
        layer.color = props["color"]
        layer.lineweight = props["lw"]
        layer.linetype = props["linetype"]
    return doc


def _title_block(msp, origin: Vec2, w: float, h: float,
                 project: str, title: str, status: str):
    o = origin
    msp.add_lwpolyline([o, (o.x+w, o.y), (o.x+w, o.y+h), (o.x, o.y+h)],
                       close=True, dxfattribs={"layer": "STR-DIM"})
    msp.add_line((o.x, o.y+h*0.4), (o.x+w, o.y+h*0.4), dxfattribs={"layer": "STR-DIM"})
    msp.add_text(f"PROYECTO: {project}", height=0.35,
                 dxfattribs={"layer": "STR-TEXT"}).set_placement((o.x+0.2, o.y+h*0.7))
    msp.add_text(f"PLANO: {title}", height=0.35,
                 dxfattribs={"layer": "STR-TEXT"}).set_placement((o.x+0.2, o.y+h*0.5))
    msp.add_text(f"ESTADO: {status}", height=0.5,
                 dxfattribs={"layer": "ANN-WATERMARK"}).set_placement((o.x+0.2, o.y+h*0.1))


def _watermark(msp, text: str, cx: float, cy: float, angle: float = 30.0):
    msp.add_text(text, height=0.9, rotation=angle,
                 dxfattribs={"layer": "ANN-WATERMARK"}).set_placement((cx, cy))


def generate_foundation_plan(report: EngineeringReport, grid: GridSpec,
                             risers: list[MEPRiser], project_id: str,
                             status: str) -> bytes:
    doc = _setup_doc()
    msp = doc.modelspace()
    Lx, Ly = (grid.nx-1)*grid.dx_m, (grid.ny-1)*grid.dy_m

    # Grid axes
    for ix in range(grid.nx):
        msp.add_line((ix*grid.dx_m, -1.0), (ix*grid.dx_m, Ly+1.0),
                     dxfattribs={"layer": "STR-GRID"})
        msp.add_text(_grid_axis_label(ix), height=0.4, dxfattribs={"layer": "STR-TEXT"}
                     ).set_placement((ix*grid.dx_m, Ly+1.2))
    for iy in range(grid.ny):
        msp.add_line((-1.0, iy*grid.dy_m), (Lx+1.0, iy*grid.dy_m),
                     dxfattribs={"layer": "STR-GRID"})
        msp.add_text(str(iy+1), height=0.4, dxfattribs={"layer": "STR-TEXT"}
                     ).set_placement((-1.6, iy*grid.dy_m))

    # Footings + columns
    for f in report.footings:
        indices = parse_grid_element_id(f.column_id)
        if indices is None:
            continue
        ix, iy = indices
        if not (0 <= ix < grid.nx and 0 <= iy < grid.ny):
            continue
        cx, cy = ix*grid.dx_m, iy*grid.dy_m
        w = f.width_m
        msp.add_lwpolyline([(cx-w/2, cy-w/2), (cx+w/2, cy-w/2),
                            (cx+w/2, cy+w/2), (cx-w/2, cy+w/2)],
                           close=True, dxfattribs={"layer": "STR-FOOT"})
        half = 0.20
        msp.add_lwpolyline([(cx-half, cy-half), (cx+half, cy-half),
                            (cx+half, cy+half), (cx-half, cy+half)],
                           close=True, dxfattribs={"layer": "STR-COL"})
        col = next((c for c in report.columns if c.column_id == f.column_id), None)
        if col:
            msp.add_text(f"{col.longitudinal_bars}\n{col.ties}", height=0.18,
                         dxfattribs={"layer": "STR-REBAR"}
                         ).set_placement((cx-half-0.1, cy-half-0.6))

    # Beams (strip between column lines)
    for b in report.beams:
        iy = int(b.beam_id[1:]) if b.beam_id[1:].isdigit() else 0
        y = min(iy, grid.ny-1) * grid.dy_m
        msp.add_lwpolyline([(0, y-0.15), (Lx, y-0.15), (Lx, y+0.15), (0, y+0.15)],
                           close=True, dxfattribs={"layer": "STR-BEAM"})
        msp.add_text(f"{b.beam_id}  As={b.as_prov_cm2:.1f}cm²  {b.stirrups}",
                     height=0.2, dxfattribs={"layer": "STR-REBAR"}
                     ).set_placement((Lx+0.3, y))

    # MEP risers
    for r in risers:
        msp.add_lwpolyline([(r.x_m-r.width_m/2, r.y_m-r.depth_m/2),
                            (r.x_m+r.width_m/2, r.y_m-r.depth_m/2),
                            (r.x_m+r.width_m/2, r.y_m+r.depth_m/2),
                            (r.x_m-r.width_m/2, r.y_m+r.depth_m/2)],
                           close=True, dxfattribs={"layer": "MEP-RISER"})
        msp.add_text(f"MEP-{r.id}", height=0.2,
                     dxfattribs={"layer": "MEP-RISER"}).set_placement(
                         (r.x_m, r.y_m-r.depth_m/2-0.35))

    # Dimensions + title + watermark
    msp.add_linear_dim(base=(0, -2.2), p1=(0, 0), p2=(Lx, 0),
                       angle=0, override={"dimtxt": 0.3}).render()
    _title_block(msp, Vec2(0, -4.5), max(Lx, 10), 3.0,
                 project_id, "PLANO ESTRUCTURAL — CIMENTACIÓN Y ARMADO", status)
    if status == "DRAFT":
        _watermark(msp, DRAFT_WATERMARK, Lx/2, Ly/2)

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode('utf-8')
