"""Pydantic v2 domain models with engineering validation."""
from __future__ import annotations
import enum, uuid
from datetime import datetime, timezone
from pydantic import BaseModel, Field, field_validator, model_validator


class DesignStatus(str, enum.Enum):
    DRAFT = "DRAFT"                 # generado por IA — requiere revisión profesional
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"           # firmado criptográficamente por profesional habilitado
    REJECTED = "REJECTED"


class MaterialSpec(BaseModel):
    concrete_fc_mpa: float = Field(28.0, ge=17.0, le=70.0)
    steel_fy_mpa: float = Field(420.0, ge=250.0, le=550.0)
    unit_weight_concrete_kn_m3: float = 24.0
    soil_bearing_kpa: float = Field(150.0, gt=0.0, le=2000.0)


class LoadSpec(BaseModel):
    dead_load_kpa: float = Field(4.8, ge=0.0)
    live_load_kpa: float = Field(2.4, ge=0.0)
    roof_live_kpa: float = Field(0.96, ge=0.0)
    seismic_zone: str = Field("2", pattern="^(0|1|2|3|4)$")
    importance_factor: float = Field(1.0, ge=0.5, le=1.5)
    site_class: str = Field("D", pattern="^[ABCD]$")
    risk_category: str = Field("II", pattern="^(I|II|III|IV)$")


class BeamSpan(BaseModel):
    id: str
    span_m: float = Field(..., gt=0.0, le=20.0)
    tributary_width_m: float = Field(..., gt=0.0, le=15.0)
    section: str = Field("0.30x0.50", pattern=r"^0\.[0-9]{2}x0\.[0-9]{2}$")


class ColumnSpec(BaseModel):
    id: str
    height_m: float = Field(..., gt=0.0, le=6.0)
    section: str = Field("0.40x0.40", pattern=r"^0\.[0-9]{2}x0\.[0-9]{2}$")
    axial_load_kn: float = Field(..., ge=0.0, le=20000.0)


class GridSpec(BaseModel):
    nx: int = Field(4, ge=2, le=30)
    ny: int = Field(4, ge=2, le=30)
    dx_m: float = Field(6.0, ge=2.0, le=12.0)
    dy_m: float = Field(6.0, ge=2.0, le=12.0)
    floors: int = Field(3, ge=1, le=60)


class MEPRiser(BaseModel):
    id: str
    x_m: float
    y_m: float
    width_m: float = Field(0.6, gt=0.0, le=3.0)
    depth_m: float = Field(0.6, gt=0.0, le=3.0)


class DesignRequest(BaseModel):
    project_id: uuid.UUID
    revision: str = Field("R0", max_length=8)
    code: str = "ACI318-19"
    material: MaterialSpec = MaterialSpec()
    loads: LoadSpec = LoadSpec()
    grid: GridSpec = GridSpec()
    beams: list[BeamSpan] = []
    columns: list[ColumnSpec] = []
    mep_risers: list[MEPRiser] = []

    @model_validator(mode="after")
    def _defaults(self):
        if not self.beams:
            self.beams = [BeamSpan(id=f"B{i}", span_m=self.grid.dx_m,
                                   tributary_width_m=self.grid.dy_m) for i in range(self.grid.ny)]
        if not self.columns:
            self.columns = [ColumnSpec(id=f"C{ix}{iy}", height_m=3.0,
                                       axial_load_kn=500.0)
                            for ix in range(self.grid.nx) for iy in range(self.grid.ny)]
        return self


class LoadCombinationResult(BaseModel):
    combo: str
    wu_kpa: float
    mu_knm: float


class BeamDesignResult(BaseModel):
    beam_id: str
    span_m: float
    wu_knm: float
    mu_knm: float
    phi_mn_knm: float
    utilization: float
    as_req_cm2: float
    as_min_cm2: float
    as_prov_cm2: float
    stirrups: str
    ok: bool


class ColumnDesignResult(BaseModel):
    column_id: str
    pu_kn: float
    phi_pn_kn: float
    utilization: float
    longitudinal_bars: str
    ties: str
    ok: bool


class FootingResult(BaseModel):
    column_id: str
    service_load_kn: float
    width_m: float
    depth_m: float
    reinforcement: str
    bearing_ok: bool


class MEPConflict(BaseModel):
    riser_id: str
    element_id: str
    overlap_area_m2: float


class EngineeringReport(BaseModel):
    project_id: str
    code: str
    combos: list[LoadCombinationResult]
    beams: list[BeamDesignResult]
    columns: list[ColumnDesignResult]
    footings: list[FootingResult]
    mep_conflicts: list[MEPConflict]
    all_checks_pass: bool
    warnings: list[str]


class ProfessionalLicense(BaseModel):
    license_number: str = Field(..., min_length=3)
    full_name: str
    jurisdiction: str


class DesignRecord(BaseModel):
    design_id: uuid.UUID
    project_id: uuid.UUID
    status: DesignStatus = DesignStatus.DRAFT
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    approved_at: datetime | None = None
    report: EngineeringReport | None = None
    dxf_path: str | None = None
    calc_memo_path: str | None = None
    sha256: str | None = None
    signature: str | None = None
    signer_did: str | None = None
    signature_payload: str | None = None
