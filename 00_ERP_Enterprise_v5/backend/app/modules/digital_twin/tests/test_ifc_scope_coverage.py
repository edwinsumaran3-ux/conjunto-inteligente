from types import SimpleNamespace

from backend.app.modules.digital_twin.domain.ifc_scope_coverage import (
    build_ifc_scope_coverage,
)


class _Member:
    def id(self):
        return 17


class _Model:
    def __init__(self, values):
        self.values = values

    def by_type(self, ifc_type):
        return self.values.get(ifc_type, [])


def test_scope_coverage_distinguishes_conceptual_and_component_backed_systems():
    member = _Member()
    modeled_water = SimpleNamespace(
        Name="Agua potable",
        LongName="",
        Description="",
        ObjectType="",
        PredefinedType="WATERSUPPLY",
        IsGroupedBy=[SimpleNamespace(RelatedObjects=[member])],
    )
    conceptual_gas = SimpleNamespace(
        Name="Propuesta conceptual — Gas",
        LongName="",
        Description="",
        ObjectType="",
        PredefinedType="GAS",
        IsGroupedBy=[],
    )
    model = _Model({
        "IfcDoor": [object()],
        "IfcWindow": [object(), object()],
        "IfcDistributionSystem": [modeled_water, conceptual_gas],
        "IfcDistributionCircuit": [],
    })

    coverage = build_ifc_scope_coverage(model)

    assert coverage["openings"]["doors"]["element_count"] == 1
    assert coverage["openings"]["windows"]["element_count"] == 2
    assert coverage["systems"]["water"]["status"] == "MODELED_REQUIRES_REVIEW"
    assert coverage["systems"]["water"]["component_count"] == 1
    assert coverage["systems"]["water"]["control_ready"] is False
    assert coverage["systems"]["gas"]["status"] == "CONCEPTUAL_ONLY"
    assert coverage["systems"]["gas"]["conceptual_system_count"] == 1
    assert coverage["systems"]["fire"]["status"] == "NOT_MODELED"
    assert coverage["profile"] == "RESIDENTIAL_COLOMBIA_CONCEPTUAL"
    assert coverage["control_ready"] is False


def test_scope_coverage_uses_feature_inventory_when_model_is_unavailable():
    coverage = build_ifc_scope_coverage(
        features=[
            {"entity_class": "IfcDoor"},
            {"entity_class": "IfcWindow"},
            {"entity_class": "IfcWindow"},
        ],
    )

    assert coverage["openings"]["doors"]["element_count"] == 1
    assert coverage["openings"]["windows"]["element_count"] == 2
    assert coverage["systems"]["water"]["status"] == "NOT_MODELED"
    assert coverage["profile"] == "IFC_MODEL_SCOPE"
