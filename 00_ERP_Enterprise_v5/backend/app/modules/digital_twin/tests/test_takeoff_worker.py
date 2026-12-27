import asyncio
from datetime import date
from uuid import UUID, uuid4

import pytest

from backend.app.modules.digital_twin.takeoff_worker import (
    _load_catalog,
    _parse_tenants,
    _with_cs05_master_fallback,
)


class _Result:
    def mappings(self):
        return self

    def all(self):
        return [{
            "country_code": "CO",
            "code": "CO-295",
            "name": "Concreto premezclado",
            "category": "Cementos",
            "unit": "m³",
            "brand_reference": None,
            "price_observation_id": uuid4(),
            "unit_price": "100",
            "currency": "COP",
            "source_name": "Catálogo",
            "source_reference": "XLSX",
            "observed_on": date(2026, 12, 1),
            "tax_treatment": "INCLUDED",
            "notes": "Mínimo=90 Máximo=110 Promedio=100",
        }]


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    def begin(self):
        return self

    async def execute(self, query, params=None):
        if "set_config" in str(query):
            return None
        return _Result()


class _SessionFactory:
    def __call__(self):
        return _Session()


def test_catalog_preserves_database_date_for_budget_persistence():
    catalog = asyncio.run(
        _load_catalog(_SessionFactory(), UUID("4df7d3d1-e9ea-4890-b57e-3d55addd66e5"))
    )

    assert catalog["CO-295"]["observed_on"] == date(2026, 12, 1)


def test_cs05_master_fills_missing_catalog_prices_without_replacing_observations():
    master_only = _with_cs05_master_fallback({}, "CO")
    observed = {
        "CO-295": {
            "minimum": "90",
            "average": "100",
            "maximum": "110",
            "source_name": "Tenant verified catalog",
        },
    }

    merged = _with_cs05_master_fallback(observed, "CO")

    assert master_only["CO-295"]["average"] == 490000
    assert merged["CO-295"]["average"] == "100"
    assert merged["CO-295"]["source_name"] == "Tenant verified catalog"
    assert _with_cs05_master_fallback({}, "PE") == {}


def test_parse_tenants_allows_empty_configuration_but_rejects_invalid_ids():
    assert _parse_tenants([], "") == []
    with pytest.raises(ValueError):
        _parse_tenants([], "no-es-uuid")
