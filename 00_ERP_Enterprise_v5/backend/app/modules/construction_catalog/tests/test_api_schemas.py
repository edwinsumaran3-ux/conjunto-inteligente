from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.app.modules.construction_catalog.api import (
    MaterialSelectionInput,
    PriceObservationInput,
)


def test_price_requires_country_currency_pair():
    with pytest.raises(ValidationError):
        PriceObservationInput(
            country_code="CO",
            currency="PEN",
            unit_price=Decimal("10.50"),
            source_type="SUPPLIER_QUOTE",
            source_name="Supplier quote",
            observed_on=date(2026, 12, 1),
            tax_treatment="UNKNOWN",
        )


def test_price_validity_cannot_end_before_observation():
    with pytest.raises(ValidationError):
        PriceObservationInput(
            country_code="PE",
            currency="PEN",
            unit_price=Decimal("10.50"),
            source_type="PUBLIC_INDEX",
            source_name="Public index",
            observed_on=date(2026, 12, 2),
            valid_until=date(2026, 12, 1),
            tax_treatment="UNKNOWN",
        )


def test_selection_requires_material_or_explicit_no_aplica():
    with pytest.raises(ValidationError):
        MaterialSelectionInput()
    with pytest.raises(ValidationError):
        MaterialSelectionInput(material_id=uuid4(), not_applicable=True)
    assert MaterialSelectionInput(not_applicable=True).not_applicable
    assert MaterialSelectionInput(material_id=uuid4()).not_applicable is False
