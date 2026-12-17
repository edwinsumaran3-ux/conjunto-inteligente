import ifcopenshell

from backend.app.modules.digital_twin.domain.ifc_budget_proposal import (
    build_ifc_budget_proposal,
)


def test_generic_ifc_budget_includes_missing_disciplines_and_openings(tmp_path):
    source = tmp_path / "empty.ifc"
    ifcopenshell.file(schema="IFC4").write(str(source))

    budget = build_ifc_budget_proposal(source, [], {}, "CO")

    coverage = budget["summary"]["scope_coverage"]
    assert coverage["openings"]["doors"]["status"] == "NOT_MODELED"
    assert coverage["systems"]["gas"]["status"] == "NOT_MODELED"
    assert "DOORS_NOT_MODELED" in budget["summary"]["scope_gaps"]
    assert any(alert["code"] == "ifc_scope_gas_system_not_modeled" for alert in budget["alerts"])
