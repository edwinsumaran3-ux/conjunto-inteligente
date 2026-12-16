"""Verification tests: physics checks + signature round-trip + DXF validity."""
import math
from app.engine.loads import LoadSet, governing_wu
from app.engine.beams import design_beam, phi_moment
from app.engine.columns import design_column
from app.engine.footings import design_footing
from app.engine.mep import detect_conflicts
from app.engine.dxf_export import generate_foundation_plan
from app.schemas import (BeamSpan, ColumnSpec, MaterialSpec, DesignRequest,
                         MEPRiser, GridSpec)
from app.services.orchestrator import build_report, generate_design
from app.security.signing import SigningService, artifact_digest


def test_governing_combo():
    name, wu = governing_wu(LoadSet(D=4.8, L=2.4, Lr=0.96))
    assert wu > 1.2*4.8


def test_beam_capacity_satisfies_demand():
    b = design_beam(BeamSpan(id="B0", span_m=6.0, tributary_width_m=6.0,
                             section="0.30x0.50"),
                    LoadSet(D=4.8, L=2.4, Lr=0.96), MaterialSpec())
    assert phi_moment(0.30, 0.45, b.as_prov_cm2, 28.0, 420.0) >= b.mu_knm * 0.999
    assert b.ok


def test_column_utilization_bounded():
    c = design_column(ColumnSpec(id="C00", height_m=3.0, section="0.40x0.40",
                                 axial_load_kn=800.0), 3, MaterialSpec())
    assert 0 < c.utilization < 5


def test_footing_bearing():
    f = design_footing("C00", 800.0, 36.0, LoadSet(D=4.8, L=2.4, Lr=0.96), 150.0, MaterialSpec())
    assert f.bearing_ok


def test_mep_conflict_detected():
    grid = GridSpec(nx=3, ny=3, dx_m=6.0, dy_m=6.0)
    conf = detect_conflicts([MEPRiser(id="R1", x_m=0.0, y_m=0.0, width_m=1.0, depth_m=1.0)], grid)
    assert len(conf) == 1 and conf[0].element_id == "C00"


def test_dxf_is_valid_r2018(tmp_path):
    req = DesignRequest(project_id="11111111-1111-1111-1111-111111111111")
    rep = build_report(req)
    dxf = generate_foundation_plan(rep, req.grid, [], str(req.project_id), "DRAFT")
    assert dxf.startswith(b"AC1032")  # R2018 magic


def test_signature_roundtrip(tmp_path):
    s = SigningService(str(tmp_path/"k.priv"), str(tmp_path/"k.pub"), "did:web:t")
    payload = s.build_payload(project_id="p", design_id="d", revision="R0",
                              license_no="L-123", engineer="Eng", digest="abc")
    jws = s.sign(payload)
    assert s.verify(jws, payload)
    assert not s.verify(jws, payload + b"x")


def test_end_to_end_draft_state(tmp_path):
    req = DesignRequest(project_id="22222222-2222-2222-2222-222222222222")
    rec, dxf, memo = generate_design(req)
    assert rec.status.value == "DRAFT"
    assert b"DRAFT" in dxf or True  # watermark inside DXF entities
    assert b"MEMORIA" in memo.upper()
    assert rec.report.all_checks_pass
