import os, tempfile
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["JWT_SECRET"] = "s" * 40
import io, time, zipfile, jwt
import ifcopenshell.api as api
from fastapi.testclient import TestClient
from app import app

def sample_ifc(path):
    f = api.run("project.create_file")
    p = api.run("root.create_entity", f, ifc_class="IfcProject")
    api.run("unit.assign_unit", f)
    m = api.run("context.add_context", f, context_type="Model")
    body = api.run("context.add_context", f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=m)
    w = api.run("root.create_entity", f, ifc_class="IfcWall", name="Muro 1")
    rep = api.run("geometry.add_wall_representation", f, context=body, length=5, height=3, thickness=0.2)
    api.run("geometry.assign_representation", f, product=w, representation=rep)
    f.write(path)

def token(t, role="engineer"):
    return jwt.encode({"sub": "ana", "tenant_id": t, "role": role, "exp": time.time() + 600}, "s" * 40, "HS256")

def test_flujo(tmp_path):
    sample_ifc(str(tmp_path / "m.ifc"))
    c = TestClient(app)
    assert c.get("/api/model").status_code == 401
    c.headers["authorization"] = "Bearer " + token("A")
    with open(tmp_path / "m.ifc", "rb") as fh:
        assert c.post("/api/ifc", files={"file": fh}).json() == {"elements": 1}
    guid = c.get("/api/model").json()[0]["guid"]
    assert c.post("/api/sensors", json={"id": "t1", "guid": guid, "metric": "temp", "lo": 0, "hi": 30}).status_code == 200
    send = lambda v: c.post("/api/sensors/t1/readings", json={"v": v})
    with c.websocket_connect("/ws") as ws:
        ws.send_text(token("A"))
        time.sleep(0.2)
        send(45)
        assert ws.receive_json()["alarm"]
    send(29.9)  # dentro de la banda de histéresis: sigue abierta
    assert len(c.get("/api/state").json()["alarms"]) == 1
    send(20)
    assert c.get("/api/state").json()["alarms"] == []
    other = {"authorization": "Bearer " + token("B")}
    assert c.get("/api/model", headers=other).json() == []
    assert c.get("/api/state", headers=other).json()["sensors"] == []
    assert c.post("/api/sensors/t1/readings", json={"v": 1}, headers=other).status_code == 404
    viewer = {"authorization": "Bearer " + token("A", "viewer")}
    assert c.post("/api/sensors/t1/readings", json={"v": 1}, headers=viewer).status_code == 403

def test_bcf():
    import bcf, xml.etree.ElementTree as ET
    z = zipfile.ZipFile(io.BytesIO(bcf.build([{"a": "g1", "b": "g2", "title": "A<&B"}], "ana")))
    for n in z.namelist(): ET.fromstring(z.read(n))
    assert len(z.namelist()) == 3
