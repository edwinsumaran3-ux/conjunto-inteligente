"""Pydantic v2 domain models with engineering validation."""
from __future__ import annotations
import enum, uuid
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator


def grid_element_id(ix: int, iy: int) -> str:
    if ix < 10 and iy < 10:
        return f"C{ix}{iy}"
    return f"C{ix}-{iy}"


def parse_grid_element_id(element_id: str) -> tuple[int, int] | None:
    if not element_id.startswith("C"):
        return None
    coordinate = element_id[1:]
    try:
        if "-" in coordinate:
            ix, iy = coordinate.split("-", maxsplit=1)
            return int(ix), int(iy)
        if len(coordinate) == 2:
            return int(coordinate[0]), int(coordinate[1])
    except ValueError:
        return None
    return None


class StructuralModel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class DesignStatus(str, enum.Enum):
    DRAFT = "DRAFT"                 # generado por IA — requiere revisión profesional
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"           # firmado criptográficamente por profesional habilitado
    REJECTED = "REJECTED"


class MaterialSpec(StructuralModel):
    concrete_fc_mpa: float = Field(28.0, ge=17.0, le=70.0)
    steel_fy_mpa: float = Field(420.0, ge=250.0, le=550.0)
    unit_weight_concrete_kn_m3: float = Field(24.0, gt=0.0, le=50.0)
    soil_bearing_kpa: float = Field(150.0, gt=0.0, le=2000.0)


class LoadSpec(StructuralModel):
    dead_load_kpa: float = Field(4.8, ge=0.0)
    live_load_kpa: float = Field(2.4, ge=0.0)
    roof_live_kpa: float = Field(0.96, ge=0.0)
    seismic_zone: str = Field("2", pattern="^(0|1|2|3|4)$")
    importance_factor: float = Field(1.0, ge=0.5, le=1.5)
    site_class: str = Field("D", pattern="^[ABCD]$")
    risk_category: str = Field("II", pattern="^(I|II|III|IV)$")


class BeamSpan(StructuralModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    span_m: float = Field(..., gt=0.0, le=20.0)
    tributary_width_m: float = Field(..., gt=0.0, le=15.0)
    section: str = Field("0.30x0.50", pattern=r"^0\.[0-9]{2}x0\.[0-9]{2}$")


class ColumnSpec(StructuralModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    height_m: float = Field(..., gt=0.0, le=6.0)
    section: str = Field("0.40x0.40", pattern=r"^0\.[0-9]{2}x0\.[0-9]{2}$")
    axial_load_kn: float = Field(..., ge=0.0, le=20000.0)


class GridSpec(StructuralModel):
    nx: int = Field(4, ge=2, le=30)
    ny: int = Field(4, ge=2, le=30)
    dx_m: float = Field(6.0, ge=2.0, le=12.0)
    dy_m: float = Field(6.0, ge=2.0, le=12.0)
    floors: int = Field(3, ge=1, le=60)


class MEPRiser(StructuralModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    x_m: float = Field(allow_inf_nan=False)
    y_m: float = Field(allow_inf_nan=False)
    width_m: float = Field(0.6, gt=0.0, le=3.0)
    depth_m: float = Field(0.6, gt=0.0, le=3.0)


class DesignRequest(StructuralModel):
    project_id: uuid.UUID
    revision: str = Field("R0", max_length=8)
    code: str = Field(
        default="ACI318-19 + ASCE7-22 (preliminar)",
        pattern=r"^ACI318-19 \+ ASCE7-22 \(preliminar\)$",
        description="Perfil realmente implementado; no representa cumplimiento NSR-10.",
    )
    material: MaterialSpec = Field(default_factory=MaterialSpec)
    loads: LoadSpec = Field(default_factory=LoadSpec)
    grid: GridSpec = Field(default_factory=GridSpec)
    beams: list[BeamSpan] = Field(default_factory=list, max_length=2000)
    columns: list[ColumnSpec] = Field(default_factory=list, max_length=900)
    mep_risers: list[MEPRiser] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _defaults(self):
        if not self.beams:
            self.beams = [BeamSpan(id=f"B{i}", span_m=self.grid.dx_m,
                                   tributary_width_m=self.grid.dy_m) for i in range(self.grid.ny)]
        if not self.columns:
            self.columns = [ColumnSpec(id=grid_element_id(ix, iy), height_m=3.0,
                                       axial_load_kn=500.0)
                            for ix in range(self.grid.nx) for iy in range(self.grid.ny)]
        return self


class LoadCombinationResult(StructuralModel):
    combo: str
    wu_kpa: float
    mu_knm: float


class BeamDesignResult(StructuralModel):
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


class ColumnDesignResult(StructuralModel):
    column_id: str
    pu_kn: float
    phi_pn_kn: float
    utilization: float
    longitudinal_bars: str
    ties: str
    ok: bool


class FootingResult(StructuralModel):
    column_id: str
    service_load_kn: float
    width_m: float
    depth_m: float
    reinforcement: str
    bearing_ok: bool


class MEPConflict(StructuralModel):
    riser_id: str
    element_id: str
    overlap_area_m2: float


class EngineeringReport(StructuralModel):
    project_id: str
    code: str
    combos: list[LoadCombinationResult]
    beams: list[BeamDesignResult]
    columns: list[ColumnDesignResult]
    footings: list[FootingResult]
    mep_conflicts: list[MEPConflict]
    all_checks_pass: bool
    warnings: list[str]


class ProfessionalLicense(StructuralModel):
    license_number: str = Field(..., min_length=3)
    full_name: str
    jurisdiction: str


class DesignRecord(StructuralModel):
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


class ProposalRequirements(StructuralModel):
    project_name: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=8000)
    site_location: str | None = Field(default=None, max_length=500)
    building_use: str = Field(min_length=1, max_length=200)
    floors: int = Field(ge=1, le=100)
    floor_elevations_m: list[float] = Field(min_length=1, max_length=100)
    units: str = Field(default="SI", pattern=r"^(SI|METRIC)$")
    seismic_zone: str | None = Field(default=None, max_length=20)
    soil_report_reference: str | None = Field(default=None, max_length=500)
    architectural_reference_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    required_formats: list[str] = Field(default_factory=lambda: ["DXF", "IFC4"])
    accepted_layers: dict[str, str] = Field(default_factory=dict, max_length=500)
    required_tables: list[str] = Field(default_factory=list, max_length=500)
    special_considerations: list[str] = Field(default_factory=list, max_length=1000)
    professional_notes: str | None = Field(default=None, max_length=8000)

    @model_validator(mode="after")
    def _validate_elevations(self):
        if len(self.floor_elevations_m) != self.floors:
            raise ValueError("floor_elevations_m debe contener una elevacion por piso")
        if any(not -1000.0 <= value <= 10000.0 for value in self.floor_elevations_m):
            raise ValueError("Elevacion fuera de rango")
        if any(current <= previous for previous, current in zip(self.floor_elevations_m, self.floor_elevations_m[1:])):
            raise ValueError("Las elevaciones deben ser estrictamente crecientes")
        for fmt in self.required_formats:
            if fmt not in {"DXF", "IFC4", "PDF", "DXF_PDF", "IFC4_PDF"}:
                raise ValueError(f"Formato requerido no soportado: {fmt}")
        return self


class CreateProposalRequest(StructuralModel):
    project_id: uuid.UUID
    title: str = Field(min_length=1, max_length=240)
    requirements: ProposalRequirements


class ProposalResponse(StructuralModel):
    proposal_id: uuid.UUID
    project_id: uuid.UUID
    title: str
    status: str
    requirements: dict
    construction_authorized: bool = False
    professional_validation_required: bool = True
