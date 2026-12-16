"""API MEP: redes conectadas, dimensionamiento, pérdidas, protecciones."""
from fastapi import FastAPI
from pydantic import BaseModel
from hydraulics import required_diameter, pressure_drop, npsh_available, fire_standpipe
from electrical import (demand_NEC, voltage_drop_1ph, voltage_drop_3ph,
                        breaker_size, short_circuit_ka)
from gas import total_btuh, gas_pipe_diameter

app = FastAPI(title="MEP Engine", version="1.0.0")

class WaterRequest(BaseModel):
    fixtures: list[str]                      # wc, lav, ducha, fregadero
    simultaneous_factor: float = 0.7
    length_m: float = 40.0
    hf_max_m: float = 8.0

FIXTURE_LPS = {"wc": 0.1, "lav": 0.1, "ducha": 0.2, "fregadero": 0.15, "lavadora": 0.2}

class ElecRequest(BaseModel):
    areas_m2: list[float]
    circuits: list[dict]                   # {name, I_A, L_m, S_mm2}
    transformer_kVA: float = 150.0
    V_LL_kV: float = 0.208

@app.post("/api/v1/mep/water")
def water(req: WaterRequest):
    Q = sum(FIXTURE_LPS[f] for f in req.fixtures) * req.simultaneous_factor
    D = required_diameter(Q, req.length_m, req.hf_max_m)
    hf = pressure_drop(Q, D, req.length_m)
    npsh = npsh_available(101.325, 2.34, 3.0, 1.5)
    return {"flow_LPS": round(Q, 3), "diameter_m": round(D, 4),
            "pressure_drop_mca": round(hf, 2),
            "npsh_available_m": round(npsh, 2), "fire": fire_standpipe()}

@app.post("/api/v1/mep/electrical")
def electrical(req: ElecRequest):
    demand_va = demand_NEC(req.areas_m2)
    drops = []
    for c in req.circuits:
        dv = voltage_drop_1ph(c["I_A"], c["L_m"], c["S_mm2"])
        drops.append({"circuit": c["name"], "drop_pct": round(dv, 2),
                      "ok_NEC_3pct": dv <= 3.0,
                      "breaker_A": breaker_size(c["I_A"] * 1.25)})
    return {"demand_va": round(demand_va, 1),
            "icc_ka": round(short_circuit_ka(req.transformer_kVA, req.V_LL_kV), 2),
            "circuits": drops}

@app.post("/api/v1/mep/gas")
def gas(appliances: list[str], length_ft: float = 50):
    btu = total_btuh(appliances)
    return {"total_BTUh": btu, "pipe_diameter_in": gas_pipe_diameter(btu / 1000, length_ft)}

@app.get("/health")
def health(): return {"status": "ok"}
