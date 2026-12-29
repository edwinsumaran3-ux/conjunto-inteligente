from backend.app.modules.structural_design_v2.engine.loads import LoadSet, strength_combinations


def test_gravity_combinations_do_not_claim_unprovided_lateral_actions():
    combinations = strength_combinations(LoadSet(D=4.8, L=2.4, Lr=0.96))
    assert combinations
    assert not any("W" in name or "E" in name for name in combinations)
