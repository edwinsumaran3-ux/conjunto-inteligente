"""API del gemelo digital: streaming WS/SSE, correlación ERP, telemetría."""
import os, asyncio, json
from fastapi import FastAPI, WebSocket
from fastapi.responses import StreamingResponse
from mqtt_ingest import TwinIngester
from predictive import VibrationMonitor, remaining_useful_life

app = FastAPI(title="Digital Twin", version="1.0.0")
ingester = TwinIngester(os.getenv("MQTT_HOST", "mosquitto"),
                        int(os.getenv("MQTT_PORT", "8883")),
                        f"redis://:{os.getenv('REDIS_PASS','x')}@redis:6379/0")
monitors: dict[str, VibrationMonitor] = {}

@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket):
    await ws.accept()
    q = await ingester.stream()
    try:
        while True:
            env = await q.get()
            dev = env["device"]
            monitors.setdefault(dev, VibrationMonitor())
            diag = monitors[dev].push(float(env["value"]))
            env["diagnostics"] = diag
            await ws.send_text(json.dumps(env))
    except Exception:
        ingester.clients.discard(q)

@app.get("/sse/telemetry")
async def sse():
    async def gen():
        q = await ingester.stream()
        try:
            while True:
                env = await q.get()
                yield "data: " + json.dumps(env) + "\n\n"
        finally:
            ingester.clients.discard(q)
    return StreamingResponse(gen(), media_type="text/event-stream")

@app.get("/api/v1/twin/erp-correlation/{asset_id}")
async def erp_corr(asset_id: str):
    """Correlación ERP: activo + orden de trabajo + telemetría más reciente."""
    r = ingester.r
    work_orders = await r.lrange(f"erp:wo:{asset_id}", 0, 9)
    last = await r.lrange(f"twin:ts:{asset_id}", 0, 0)
    return {"asset": asset_id, "open_work_orders": len(work_orders),
            "last_telemetry": json.loads(last[0]) if last else None}

@app.get("/api/v1/twin/rul/{asset_id}")
def rul(current_mm: float, wear_rate_mm_h: float):
    return {"RUL_hours": remaining_useful_life(current_mm, wear_rate_mm_h)}

@app.get("/health")
def health(): return {"status": "ok", "streaming": ["WS", "SSE"], "mqtt": "mTLS"}
