import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

INGESTION_SRC = (
    Path(__file__).resolve().parents[1] / "services" / "ingestion" / "src"
)
sys.path.insert(0, str(INGESTION_SRC))
spec = importlib.util.spec_from_file_location(
    "vigilancia_ingestion_main", INGESTION_SRC / "main.py"
)
ingestion = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ingestion
spec.loader.exec_module(ingestion)


@pytest.mark.parametrize("route_path", ["/ingest", "/events", "/incidents"])
def test_sensitive_ingestion_routes_have_auth_dependencies(route_path):
    route = next(route for route in ingestion.app.routes if route.path == route_path)

    assert route.dependant.dependencies


def test_ingestion_rejects_missing_auth_configuration(monkeypatch):
    monkeypatch.setattr(ingestion, "OPERATOR_TOKEN", "")
    monkeypatch.setattr(ingestion, "INGEST_API_KEY", "")

    with pytest.raises(HTTPException) as read_error:
        ingestion.require_operator(None)
    with pytest.raises(HTTPException) as ingest_error:
        ingestion.require_ingest_key(None)

    assert read_error.value.status_code == 503
    assert ingest_error.value.status_code == 503


def test_ingestion_rejects_invalid_keys_and_accepts_valid_keys(monkeypatch):
    monkeypatch.setattr(ingestion, "OPERATOR_TOKEN", "operator-test")
    monkeypatch.setattr(ingestion, "INGEST_API_KEY", "ingest-test")

    with pytest.raises(HTTPException) as read_error:
        ingestion.require_operator("wrong")
    with pytest.raises(HTTPException) as ingest_error:
        ingestion.require_ingest_key("wrong")

    assert read_error.value.status_code == 401
    assert ingest_error.value.status_code == 401
    assert ingestion.require_operator("operator-test") is None
    assert ingestion.require_ingest_key("ingest-test") is None
