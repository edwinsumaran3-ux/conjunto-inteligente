import os, tempfile, time
d = tempfile.mkdtemp()
os.environ.update(BIM_DB_URL=f"sqlite+aiosqlite:///{d}/t.db", BIM_OUTPUT_DIR=d, BIM_JWT_SECRET="s"*40,
                  BIM_ED25519_PRIVATE_KEY_PATH=f"{d}/k", BIM_ED25519_PUBLIC_KEY_PATH=f"{d}/p")
import jwt
from fastapi.testclient import TestClient
from app.main import app

def auth(**c):
    return {"authorization": "Bearer " + jwt.encode({"sub": "u", "exp": time.time()+60, **c}, "s"*40, "HS256")}

def test_aprobacion():
    c, base = TestClient(app), "/api/v1/digital-twin/bim/design"
    body = {"project_id": "11111111-1111-1111-1111-111111111111"}
    lic = {"license_number": "L-1", "full_name": "Ana", "jurisdiction": "CO"}
    eng = auth(role="engineer", license="L-1")
    assert c.post(f"{base}/generate", json=body).status_code == 401
    gen = lambda: c.post(f"{base}/generate", json=body, headers=eng).json()
    i = gen()["design_id"]
    assert c.post(f"{base}/{i}/approve", json=lic, headers=auth(role="viewer")).status_code == 403
    assert c.post(f"{base}/{i}/approve", json=lic, headers=eng).status_code == 200
    assert c.get(f"{base}/{i}/verify").json()["signature_ok"]
    r = gen()                                      # archivo alterado antes de aprobar
    open(r["dxf_path"], "ab").write(b"x")
    assert c.post(f"{base}/{r['design_id']}/approve", json=lic, headers=eng).status_code == 409
