"""API del motor estructural certificado."""
from fastapi import FastAPI
from pydantic import BaseModel
from loads import LoadCase, factored_load
from fem import Model3D
import design

app = FastAPI(title="Structural Engine", version="1.0.0")

class FrameRequest(BaseModel):
    nodes: list[list[float]]
    elements: list[dict]
    loads: list[LoadCase]
    fy_MPa: float = 250
    Ag_mm2: float = 5000

@app.post("/api/v1/structural/analyze")
def analyze(req: FrameRequest):
    combos = factored_load(req.loads)
    Pu = max(c[1] for c in combos)
    model = Model3D(len(req.nodes))
    for e in req.elements:
        model.add_element(e["n1"], e["n2"], e["section"])
    for f in req.elements[0].get("supports", []):
        model.fix(f)
    model.add_nodal_load(1, 0.0, -Pu * 1000)
    result = model.solve()
    cap = design.steel_capacity_AISC360(req.fy_MPa, 400, req.Ag_mm2)
    ok = Pu <= cap["governing_kN"]
    return {"combinations": combos, "fem": result, "capacity": cap,
            "design_ok": ok, "utilization": round(Pu / cap["governing_kN"], 3)}

@app.post("/api/v1/structural/concrete-beam")
def beam(b: int, h: int, d: int, As: int, fc: float, fy: float):
    return design.concrete_beam_ACI318(b, h, d, As, fc, fy)

@app.get("/health")
def health():
    return {"status": "ok", "codes": ["ACI 318-19", "AISC 360-16", "NSR-10"]}
