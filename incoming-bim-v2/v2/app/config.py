"""Runtime configuration loaded from environment (12-factor)."""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BIM_", env_file=".env", extra="ignore")

    service_name: str = "structural-bim-service"
    api_prefix: str = "/api/v1/digital-twin/bim"
    output_dir: str = "/data/dxf"
    db_url: str = "postgresql+asyncpg://bim:bim@localhost:5432/bim"
    redis_url: str = "redis://localhost:6379/0"
    ed25519_private_key_path: str = "/secrets/ed25519_signing.key"
    ed25519_public_key_path: str = "/secrets/ed25519_signing.pub"
    org_did: str = "did:web:example-engineering.com"
    max_span_m: float = 20.0
    default_code: str = "ACI318-19"
    default_seismic_code: str = "ASCE7-22"
    enable_mep_collision_check: bool = True
    draft_watermark: str = "DRAFT — NO CONSTRUIR / NO PERMISO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
