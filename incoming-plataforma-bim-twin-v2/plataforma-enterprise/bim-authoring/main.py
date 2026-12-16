"""API de autoría BIM: familias, restricciones, sólidos 3D, versionado."""
from fastapi import FastAPI
from params import wall_family
from geometry import wall_solid, grid_axes, levels, Point3D
from versioning import ModelHistory

app = FastAPI(title="BIM Authoring", version="1.0.0")
history = ModelHistory()

@app.post("/api/v1/bim/wall")
def create_wall(length: float, height: float, thickness: float = 0.15):
    fam = wall_family(length, height, thickness)
    solid = wall_solid(Point3D(0, 0, 0), length, height, thickness)
    guid = hash((round(length,3), round(height,3))) % (10**12)
    return {"family": "Wall", "params": {k: p.value for k, p in fam.params.items()},
            "solid": solid, "GlobalId": f"guid-{guid}"}

@app.post("/api/v1/bim/grids")
def grids(sx: float = 6.0, sy: float = 6.0, nx: int = 5, ny: int = 5):
    return {"axes": grid_axes(sx, sy, nx, ny)}

@app.post("/api/v1/bim/levels")
def lv(base: float = 0.0, n: int = 4, h: float = 3.0):
    return {"levels": levels(base, n, h)}

@app.post("/api/v1/bim/commit")
def commit(model: dict, author: str, comment: str):
    return {"rev": history.commit(model, author, comment),
            "hash": history.hash(len(history.revisions))}

@app.get("/api/v1/bim/diff")
def diff(a: int, b: int):
    return history.diff(a, b)

@app.get("/health")
def health(): return {"status": "ok"}
