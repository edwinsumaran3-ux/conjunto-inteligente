"""API Open BIM: validación IFC, IDS, roundtrip, colisiones, BCF."""
from fastapi import FastAPI, UploadFile
import shutil, tempfile, os
from validate import validate_schema, check_guids_preserved
from clash import detect_collisions
from bcf import BCF

app = FastAPI(title="Open BIM", version="1.0.0")
bcf = BCF()

@app.post("/api/v1/openbim/validate")
async def validate(file: UploadFile):
    path = tempfile.mktemp(suffix=".ifc")
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    result = validate_schema(path)
    os.unlink(path)
    return result

@app.post("/api/v1/openbim/roundtrip")
async def roundtrip(orig: UploadFile, rt: UploadFile):
    p1, p2 = tempfile.mktemp(suffix=".ifc"), tempfile.mktemp(suffix=".ifc")
    for src, dst in ((orig, p1), (rt, p2)):
        with open(dst, "wb") as f:
            shutil.copyfileobj(src.file, f)
    result = check_guids_preserved(p1, p2)
    os.unlink(p1); os.unlink(p2)
    return result

@app.post("/api/v1/openbim/clashes")
def clashes(elements: list[dict]):
    return {"clashes": detect_collisions(elements), "count": len(detect_collisions(elements))}

@app.post("/api/v1/bcf/topic")
def bcf_topic(title: str, type_: str = " clash", priority: str = "High", author: str = "bim.coordinator"):
    tid = bcf.create_topic(title, type_.strip(), priority, author)
    return {"topic_guid": tid, "status": "Open"}

@app.get("/api/v1/bcf/export")
def bcf_export():
    data = bcf.export_zip()
    return {"bcfzip_base64_len": len(data), "format": "BCF 2.1"}

@app.get("/health")
def health(): return {"status": "ok", "ids": "IDS 1.0", "bcf": "2.1"}
