import ifcopenshell
import ifcopenshell.api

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


def test_inferred_unapproved_element_is_kept_as_quantity_but_excluded_from_cost(tmp_path):
    model = ifcopenshell.file(schema="IFC4")
    beam = ifcopenshell.api.run("root.create_entity", file=model, ifc_class="IfcBeam", name="Viga inferida")
    source = ifcopenshell.api.run("pset.add_pset", file=model, product=beam, name="BIMPro_Source")
    ifcopenshell.api.run("pset.edit_pset", file=model, pset=source, properties={
        "BudgetEligibility": "NOT_APPROVED",
        "RequiresProfessionalReview": True,
    })
    path = tmp_path / "inferred.ifc"
    model.write(str(path))

    budget = build_ifc_budget_proposal(path, [{
        "express_id": beam.id(), "global_id": beam.GlobalId, "entity_class": "IfcBeam",
        "quantity_code": "Qto_BeamBaseQuantities.Length", "unit": "m", "value": 4.0,
        "method": "qto_ifc",
    }], {"concrete": {"name": "Viga inferida", "unit": "m", "average": 100}}, "CO")

    line = budget["lines"][0]
    assert line["work_quantity"] == 4.0
    assert line["price_source"] == "NO_PRICE"
    assert line["line_type"] == "IFC quantity - excluded pending review"
    assert budget["summary"]["excluded_pending_review_lines"] == 1
    assert budget["summary"]["priced_subtotal_average"] == 0
