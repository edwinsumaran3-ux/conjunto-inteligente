"""BIM + gemelo digital: IFC -> elementos 3D -> sensores -> alarmas en vivo."""
import asyncio, json, os, sqlite3, tempfile, time, uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, HTTPException, WebSocket, WebSocketDisconnect, Depends, Header
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response
from pydantic import BaseModel, Field
import jwt, bcf

SECRET = os.environ["JWT_SECRET"]  # el mismo HS256 del ERP
if len(SECRET) < 32: raise RuntimeError("JWT_SECRET: mínimo 32 caracteres")
db = sqlite3.connect(os.getenv("DB_PATH", "twin_v2.db"), check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS element(tenant TEXT,guid TEXT,type TEXT,name TEXT,level TEXT,psets TEXT,mesh TEXT,PRIMARY KEY(tenant,guid));
CREATE TABLE IF NOT EXISTS sensor(tenant TEXT,id TEXT,guid TEXT,metric TEXT,unit TEXT,lo REAL,hi REAL,PRIMARY KEY(tenant,id));
CREATE TABLE IF NOT EXISTS reading(tenant TEXT,sensor TEXT,ts REAL,value REAL);
CREATE INDEX IF NOT EXISTS ix ON reading(tenant,sensor,ts);
CREATE TABLE IF NOT EXISTS alarm(id TEXT PRIMARY KEY,tenant TEXT,sensor TEXT,opened REAL,closed REAL,value REAL,ack TEXT);
""")
clients: dict[WebSocket, str] = {}

def rows(sql, *a): return [dict(r) for r in db.execute(sql, a)]

def decode(token):
    c = jwt.decode(token, SECRET, algorithms=["HS256"], options={"require": ["exp", "sub", "tenant_id"]})
    return {"tenant": str(c["tenant_id"]), "user": str(c["sub"]), "role": c.get("role", "viewer")}

def user(authorization: str = Header("")):
    try: return decode(authorization.removeprefix("Bearer "))
    except jwt.PyJWTError: raise HTTPException(401, "token inválido o vencido")

def writer(u=Depends(user)):
    if u["role"] not in ("admin", "engineer"): raise HTTPException(403, "rol sin permiso de escritura")
    return u

async def broadcast(tenant, msg):
    for ws, t in list(clients.items()):
        if t != tenant: continue
        try: await ws.send_json(msg)
        except Exception: clients.pop(ws, None)

async def ingest(tenant: str, sid: str, value: float, ts: float | None = None):
    s = db.execute("SELECT * FROM sensor WHERE tenant=? AND id=?", (tenant, sid)).fetchone()
    if not s: raise HTTPException(404, "sensor no registrado")
    ts = ts or time.time()
    with db:
        db.execute("INSERT INTO reading VALUES(?,?,?,?)", (tenant, sid, ts, value))
        al = db.execute("SELECT id FROM alarm WHERE tenant=? AND sensor=? AND closed IS NULL", (tenant, sid)).fetchone()
        lo, hi = s["lo"], s["hi"]
        band = (hi - lo) * 0.02  # histéresis: evita alarmas intermitentes
        if not al and not lo <= value <= hi:
            db.execute("INSERT INTO alarm VALUES(?,?,?,?,NULL,?,NULL)", (str(uuid.uuid4()), tenant, sid, ts, value))
        elif al and lo + band <= value <= hi - band:
            db.execute("UPDATE alarm SET closed=? WHERE id=?", (ts, al["id"]))
    active = bool(db.execute("SELECT 1 FROM alarm WHERE tenant=? AND sensor=? AND closed IS NULL", (tenant, sid)).fetchone())
    await broadcast(tenant, {"sensor": sid, "guid": s["guid"], "value": value, "ts": ts, "unit": s["unit"], "alarm": active})

def start_mqtt(loop):
    host = os.getenv("MQTT_HOST")
    if not host: return None
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if os.getenv("MQTT_CA"):
        c.tls_set(os.environ["MQTT_CA"], os.getenv("MQTT_CERT"), os.getenv("MQTT_KEY"))
    if os.getenv("MQTT_USER"): c.username_pw_set(os.environ["MQTT_USER"], os.getenv("MQTT_PASS"))
    def on_message(_c, _u, m):
        try:  # tema twin/<sensor>, carga {"v": número}
            v = float(json.loads(m.payload)["v"])
            asyncio.run_coroutine_threadsafe(ingest(*m.topic.split("/")[1:3], v), loop)
        except (ValueError, KeyError, TypeError): pass
    c.on_connect = lambda c, *a: c.subscribe("twin/+/+")
    c.on_message = on_message
    c.connect_async(host, int(os.getenv("MQTT_PORT", "8883")))
    c.loop_start()
    return c

@asynccontextmanager
async def lifespan(_):
    c = start_mqtt(asyncio.get_running_loop())
    yield
    if c: c.loop_stop()

app = FastAPI(title="BIM Twin", lifespan=lifespan)

def parse_ifc(path):
    import ifcopenshell, ifcopenshell.geom, ifcopenshell.util.element as ue
    f = ifcopenshell.open(path)
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    for e in f.by_type("IfcElement"):
        if e.is_a("IfcOpeningElement") or not e.Representation: continue
        try: g = ifcopenshell.geom.create_shape(st, e).geometry
        except RuntimeError: continue
        level = ue.get_container(e)
        yield (e.GlobalId, e.is_a(), e.Name or "", level.Name if level else "",
               json.dumps(ue.get_psets(e), default=str),
               json.dumps({"v": list(g.verts), "i": list(g.faces)}))

@app.post("/api/ifc")
def upload(file: UploadFile, u=Depends(writer)):
    with tempfile.NamedTemporaryFile(suffix=".ifc") as t:
        while chunk := file.file.read(1 << 20):
            t.write(chunk)
            if t.tell() > 200 << 20: raise HTTPException(413, "máximo 200 MB")
        t.flush()
        try: found = list(parse_ifc(t.name))
        except Exception as e: raise HTTPException(422, f"IFC no legible: {e}")
    if not found: raise HTTPException(422, "el IFC no tiene geometría")
    with db:  # reemplaza el modelo; los sensores siguen ligados por GlobalId
        db.execute("DELETE FROM element WHERE tenant=?", (u["tenant"],))
        db.executemany("INSERT INTO element VALUES(?,?,?,?,?,?,?)", [(u["tenant"], *f) for f in found])
    return {"elements": len(found)}

@app.get("/api/model")
def model(u=Depends(user)):
    return [{**r, "mesh": json.loads(r["mesh"]), "psets": json.loads(r["psets"])} for r in rows("SELECT * FROM element WHERE tenant=?", u["tenant"])]

def find_clashes(tenant, tol=0.01):
    """Fase amplia AABB: son candidatos, no colisiones confirmadas."""
    boxes = []
    for r in rows("SELECT guid,type,name,mesh FROM element WHERE tenant=? ORDER BY guid", tenant):
        v = json.loads(r["mesh"])["v"]
        boxes.append((r, [min(v[i::3]) for i in range(3)], [max(v[i::3]) for i in range(3)]))
    boxes.sort(key=lambda x: x[1][0])
    out = []
    for i, (a, alo, ahi) in enumerate(boxes):
        for b, blo, bhi in boxes[i + 1:]:
            if blo[0] > ahi[0] - tol: break
            depth = min(min(ahi[k], bhi[k]) - max(alo[k], blo[k]) for k in range(3))
            if depth > tol:
                out.append({"a": a["guid"], "b": b["guid"], "title": f'{a["name"] or a["type"]} / {b["name"] or b["type"]}', "depth": round(depth, 3)})
                if len(out) == 500: return out
    return out

@app.get("/api/clashes")
def clashes(u=Depends(user)): return find_clashes(u["tenant"])

@app.get("/api/bcf")
def export_bcf(u=Depends(user)):
    return Response(bcf.build(find_clashes(u["tenant"]), u["user"]), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=colisiones.bcfzip"})

class Sensor(BaseModel):
    id: str = Field(pattern=r"^[\w-]{1,64}$")
    guid: str
    metric: str
    unit: str = ""
    lo: float
    hi: float

@app.post("/api/sensors")
def add_sensor(s: Sensor, u=Depends(writer)):
    if s.lo >= s.hi: raise HTTPException(422, "lo debe ser menor que hi")
    if not rows("SELECT 1 FROM element WHERE tenant=? AND guid=?", u["tenant"], s.guid): raise HTTPException(404, "elemento inexistente")
    with db: db.execute("INSERT OR REPLACE INTO sensor VALUES(?,?,?,?,?,?,?)", (u["tenant"], *s.model_dump().values()))
    return s

class Reading(BaseModel):
    v: float = Field(allow_inf_nan=False)

@app.post("/api/sensors/{sid}/readings")
async def post_reading(sid: str, r: Reading, u=Depends(writer)):
    await ingest(u["tenant"], sid, r.v)
    return {"ok": True}

@app.get("/api/state")
def state(u=Depends(user)):
    t = u["tenant"]
    return {"sensors": rows("SELECT s.*,(SELECT value FROM reading WHERE tenant=s.tenant AND sensor=s.id ORDER BY ts DESC LIMIT 1) value FROM sensor s WHERE tenant=?", t),
            "alarms": rows("SELECT a.*,s.guid FROM alarm a JOIN sensor s ON s.id=a.sensor AND s.tenant=a.tenant WHERE a.tenant=? AND closed IS NULL", t)}

@app.post("/api/alarms/{aid}/ack")
def ack(aid: str, u=Depends(writer)):
    with db: n = db.execute("UPDATE alarm SET ack=? WHERE id=? AND tenant=?", (u["user"], aid, u["tenant"])).rowcount
    if not n: raise HTTPException(404)
    return {"ok": True}

@app.websocket("/ws")
async def ws_live(ws: WebSocket):
    await ws.accept()
    try:
        clients[ws] = decode(await asyncio.wait_for(ws.receive_text(), 5))["tenant"]
        while True: await ws.receive_text()
    except (jwt.PyJWTError, asyncio.TimeoutError): await ws.close(1008)
    except WebSocketDisconnect: pass
    finally: clients.pop(ws, None)

app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True))
