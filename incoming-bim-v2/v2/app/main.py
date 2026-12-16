"""Application entrypoint: uvicorn app.main:app --host 0.0.0.0 --port 8000"""
from fastapi import FastAPI
from app.config import get_settings
from app.api.routes import router

app = FastAPI(title="Structural BIM Generation Service",
              version="1.0.0",
              description="Genera planos estructurales DXF + memoria de calculo. "
                          "Salida DRAFT hasta aprobacion profesional firmada (Ed25519).")
app.include_router(router, prefix=get_settings().api_prefix,
                   tags=["digital-twin/bim"])


@app.get("/healthz")
async def health():
    return {"status": "ok", "service": get_settings().service_name}
