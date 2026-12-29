/** Cliente tipado del API del gemelo digital. Sin dependencias; errores explícitos (nunca se tragan). */
import { uncachedUrl } from "../../src/httpCache";

export type ConversionCapabilityReason = "not_configured" | "unavailable" | "dwg_disabled" | "gpl_review_required" | null;

export interface ConversionCapabilities {
  converter_available: boolean;
  dxf_to_ifc_enabled: boolean;
  dwg_to_dxf_enabled: boolean;
  cad_agent_configured: boolean;
  reason: ConversionCapabilityReason;
}

export interface CadAgentReport {
  agent: string;
  label: string;
  status: "analysis-only";
  requires_human_review: boolean;
  report: string;
  provider: string;
  model: string | null;
  professional_validation_required?: true;
  professional_validation_status?: "PENDING_PROFESSIONAL_VALIDATION";
}

export interface CadAgentAnalysis {
  request_id: string;
  status: "analysis-only";
  source: { filename: string; sha256: string; entity_count: number; units: string; warnings: string[] };
  agents: CadAgentReport[];
  warnings: string[];
  ifc_generated: false;
  professional_validation_required?: true;
  professional_validation_status?: "PENDING_PROFESSIONAL_VALIDATION";
}

export interface SignedCadAgentAnalysis extends CadAgentAnalysis {
  integrity_payload: string;
  integrity_signature: string;
}

export interface StructuralReadinessCheck {
  code: string;
  severity: "warning" | "info";
  title: string;
  evidence: string;
  recommended_action: string;
}

export interface StructuralReadinessReport {
  report_version?: "structural-readiness-v1" | "structural-readiness-v2";
  filename: string;
  schema: string;
  project_name: string | null;
  analyzed_at: string;
  status: "PRELIMINARY_REVIEW_REQUIRED";
  inventory: Record<string, number>;
  units?: Record<string, { status: "DECLARED" | "NOT_DECLARED"; label: string | null; scale_to_si: number | null }>;
  coverage: {
    structural_element_count: number;
    elements_with_quantities: number;
    elements_with_materials: number;
    elements_with_global_ids?: number;
    elements_with_placements?: number;
  };
  analysis_contract?: {
    scope: "STRUCTURAL_ANALYSIS_ONLY";
    status: "BLOCKED_INPUTS_NOT_PROVIDED";
    entities: Record<string, number>;
    required_inputs: string[];
    missing_inputs_are_not_inferred: boolean;
  };
  entity_type_counts: Record<string, number>;
  checks: StructuralReadinessCheck[];
  disclaimer: string;
}

export interface StructuralDesignRequest {
  project_id: string;
  revision: string;
  code: "ACI318-19 + ASCE7-22 (preliminar)";
  material: {
    concrete_fc_mpa: number;
    steel_fy_mpa: number;
    soil_bearing_kpa: number;
  };
  loads: {
    dead_load_kpa: number;
    live_load_kpa: number;
    roof_live_load_kpa: number;
  };
  grid: {
    nx: number;
    ny: number;
    dx_m: number;
    dy_m: number;
    floors: number;
  };
  columns: Array<{
    id: string;
    height_m: number;
    section: "0.40x0.40";
    axial_load_kn: number;
  }>;
}

export interface StructuralDesignDraft {
  design_id: string;
  project_id: string;
  revision: string;
  status: "DRAFT";
  artifact_sha256: string;
  report: {
    code: string;
    implemented_preliminary_checks_pass: boolean;
    beams: Array<{ beam_id: string; ok: boolean; utilization: number }>;
    columns: Array<{ column_id: string; ok: boolean; utilization: number }>;
    footings: Array<{ column_id: string; bearing_ok: boolean; width_m: number; depth_m: number; reinforcement: string }>;
    mep_conflicts: Array<{ riser_id: string; element_id: string; overlap_area_m2: number }>;
    warnings: string[];
  };
  artifacts: {
    dxf: string;
    memo: string;
    verify: string;
  };
  professional_validation: {
    endpoint: string;
    project_id: string;
    deliverable_id: string;
    deliverable_version: string;
    content_sha256: string;
  };
  professional_validation_required: true;
  construction_authorized: false;
}

export interface StructuralDesignSummary {
  id: string;
  project_id: string;
  revision: string;
  status: "DRAFT";
  artifact_sha256: string;
  created_at: string;
}

export interface DxfPreflightReport {
  report_version: "dxf-preflight-v1";
  status: "NEEDS_REVIEW" | "PREANALYSIS_COMPLETE";
  source: {
    filename: string;
    sha256: string;
    dxf_version: string;
    entity_count_modelspace: number;
    units_code: number;
    units_name: string;
    coordinate_bounds: { minimum: number[]; maximum: number[]; size: number[] } | null;
  };
  unit_analysis: {
    status: "NEEDS_REVIEW" | "HEADER_CONSISTENT" | "HEADER_UNVERIFIED";
    reason: string;
    header_factor_to_meters: number | null;
    dimension_count: number;
    dimension_values_median_drawing_units: number | null;
    recommended_unit: "m" | "mm" | null;
    recommendation_reason: string | null;
    hypotheses: Array<{
      interpretation: string;
      factor_to_meters: number;
      dimension_plausibility: number | null;
      drawing_extent_m: number[] | null;
    }>;
    alternative_hypothesis: {
      interpretation: string;
      factor_to_meters: number;
      dimension_plausibility: number | null;
      drawing_extent_m: number[] | null;
    } | null;
  };
  layer_analysis: {
    layers: Array<{
      name: string;
      entity_count: number;
      entity_types: Record<string, number>;
      classification_candidates: string[];
      classification_status: string;
    }>;
    ambiguous_layer_names: string[];
    ambiguous_entity_count: number;
    ambiguous_entities: Array<{
      handle: string;
      entity_type: string;
      layer: string;
      block_name: string | null;
      candidates: string[];
    }>;
  };
  discipline_coverage: Record<string, {
    status: "EVIDENCE_FOUND" | "NOT_DETECTED";
    layer_name_matches: string[];
    note: string;
  }>;
  blocking_issues: string[];
  warnings: string[];
}

export type DxfUnitOverride = "header" | "m" | "mm";
export type DxfUnitSelection = DxfUnitOverride | "auto";
export type DxfUnitSelectionMode = "automatic" | "manual" | "declared";
export type DxfRoofConfiguration = "pitched" | "residential-slabs-015" | "residential-slabs-015-pitched" | "none";

export interface DxfToIfcConversion {
  conversion_id: string;
  model_version_id: string;
  cde_document_id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  entity_count: number;
  viewer_url?: string | null;
  report: {
    status: string;
    quality: string;
    source_entity_count: number;
    excluded_annotation_entity_count?: number;
    converted_entity_count: number;
    geometry_validation_failures: number;
    unit_override?: DxfUnitOverride;
    unit_selection_mode?: DxfUnitSelectionMode;
    unit_scale_to_meters?: number;
    roof_configuration?: DxfRoofConfiguration;
    inferred_interfloor_slabs?: { generated: number; items: { storey: string; next_storey: string | null; footprint_area_m2: number; thickness_m: number; status: string }[]; thickness_m: number };
    inferred_roof?: { generated: boolean; profile: string; storey: string | null; footprint_area_m2?: number | null; thickness_m: number; cost_status: string; status: string };
    classification_summary?: {
      excluded_entity_count: number;
      excluded_entity_reason_counts: Record<string, number>;
      excluded_entities: Array<{
        handle: string;
        entity_type: string | null;
        layer: string | null;
        block_name: string | null;
        reason: string;
        classification_status: string | null;
        classification_candidates: string[];
      }>;
      excluded_entities_truncated: boolean;
    };
    sanitation_assessment?: DxfSanitationAssessment;
    sensor_count?: number;
    space_count?: number;
    warnings: string[];
    cad_agent_analysis?: CadAgentAnalysis;
  };
  idempotent: boolean;
}

export interface TakeoffRunAccepted {
  run_id: string;
  status: string;
  status_url: string;
  input_sha256: string;
  idempotent_replay: boolean;
}

export interface TakeoffRunStatus {
  id: string;
  status: string;
  costing_status: string | null;
  summary: Record<string, unknown> | null;
  error_code: string | null;
}

export interface IfcImportResult {
  model_version_id: string;
  cde_document_id: string;
  schema: string;
  entity_count: number;
  relation_count: number;
  materialized_nodes: number;
  sha256: string;
}

export interface DxfSanitationAssessment {
  schema_version: string;
  generated_at_utc: string;
  overall_status: string;
  contract_budget_eligibility: string;
  preliminary_takeoff_eligibility: string;
  source: { filename: string | null; sha256: string | null };
  generated: {
    element_count: number;
    category_counts: Record<string, number>;
    ifc_sha256?: string;
    unit_decision: {
      status: string;
      selected_interpretation: string;
      factor_to_meters: number;
      selection_mode: string;
      automatic_selection_applied?: boolean;
    };
    roof_configuration: string;
    completed_or_proposed_items: Array<{ item: string; status: string; details: string }>;
  };
  unresolved: {
    gap_count: number;
    gaps: Array<{
      id: string;
      severity: string;
      status: string;
      finding: string;
      required_action: string;
      responsible: string;
    }>;
    excluded_entity_count: number;
    excluded_entity_reason_counts: Record<string, number>;
    ambiguous_entity_count: number;
    structural_evidence_status: string;
    mep_evidence_status: string;
  };
  decision: string;
}

export interface ConstructionMaterial {
  id: string;
  country_code: "CO" | "PE";
  code: string;
  name: string;
  category: string;
  unit: string;
  price_observation_id: string | null;
  unit_price: string | null;
  currency: "COP" | "PEN" | null;
  source_type: string | null;
  source_name: string | null;
  observed_on: string | null;
  valid_until: string | null;
  tax_treatment: "INCLUDED" | "EXCLUDED" | "UNKNOWN" | null;
  tax_code: string | null;
  price_status: "NO_OBSERVATION" | "VALIDITY_UNKNOWN" | "EXPIRED" | "WITHIN_VALIDITY";
}

export interface MaterialSelection {
  element_global_id: string;
  material_id: string | null;
  not_applicable: boolean;
  selection_note: string | null;
  selected_at: string;
  code?: string | null;
  name?: string | null;
}

export interface ConstructionImportResult {
  dry_run: boolean;
  file_sha256?: string;
  rows_total?: number;
  rows_valid?: number;
  rows_invalid?: number;
  can_import?: boolean;
  errors?: { row: number; errors: string[] }[];
  import_batch_id?: string;
  rows_imported?: number;
}

export interface MaterialTaxEstimate {
  status: string;
  currency: string;
  base_amount: string;
  tax_amount: string | null;
  total_amount: string | null;
  tax_code: string | null;
}

export interface ConstructionCostIndex {
  country_code: "CO" | "PE";
  source_name: string;
  source_url: string | null;
  series_code: string;
  series_name: string;
  region_code: string | null;
  reference_period: string;
  index_value: string;
  base_period: string | null;
  published_on: string | null;
}

export class Api {
  private currentToken: string;
  private currentAuthVersion = 0;

  constructor(public base = "", token = "") { this.currentToken = token; }

  get token() { return this.currentToken; }
  set token(value: string) {
    if (value !== this.currentToken) {
      this.currentToken = value;
      this.currentAuthVersion += 1;
    }
  }
  get authVersion() { return this.currentAuthVersion; }

  private url(p: string, namespace: "digital-twin" | "construction" | "reports" | "structural-design-v2" = "digital-twin") { return `${this.base.replace(/\/$/, "")}/api/v1/${namespace}${p}`; }
  async req(path: string, init: RequestInit = {}, namespace: "digital-twin" | "construction" | "reports" | "structural-design-v2" = "digital-twin"): Promise<Response> {
    const token = this.token, authVersion = this.authVersion;
    const method = (init.method || "GET").toUpperCase();
    const url = method === "GET" ? uncachedUrl(this.url(path, namespace)) : this.url(path, namespace);
    const r = await fetch(url, { ...init, cache: "no-store", headers: { ...(init.headers || {}), Authorization: `Bearer ${token}` } });
    if (!r.ok) {
      const body = await r.text().catch(() => "");
      if (authVersion !== this.authVersion) throw new ApiError(409, path, "Superseded request", authVersion);
      throw new ApiError(r.status, path, body, authVersion);
    }
    if (authVersion !== this.authVersion) throw new ApiError(409, path, "Superseded request", authVersion);
    return r;
  }
  json<T = any>(path: string): Promise<T> { return this.req(path).then((r) => r.json()); }
  async postJson<T = any>(path: string, body: unknown): Promise<T> {
    return (await this.req(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).json();
  }
  private constructionJson<T>(path: string): Promise<T> {
    return this.req(path, {}, "construction").then((response) => response.json());
  }
  private constructionWrite<T>(path: string, method: "POST" | "PUT", body: unknown): Promise<T> {
    return this.req(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, "construction")
      .then((response) => response.json());
  }
  /** Login real (/auth/login). Devuelve el token; la sesión lo guarda tras validar el primer endpoint protegido. */
  async login(tenantId: string, email: string, password: string): Promise<string> {
    const r = await fetch(`${this.base.replace(/\/$/, "")}/api/v1/auth/login`, { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password, tenant_id: tenantId }) });
    if (!r.ok) throw new ApiError(r.status, "/auth/login", await r.text().catch(() => ""));
    const token = (await r.json()).access_token;
    if (typeof token !== "string" || !token) throw new Error("El servicio de autenticación no devolvió un token.");
    return token;
  }
  /** Flujo operativo real del equipo: anomalía -> diagnóstico -> cadena de falla -> orden de mantenimiento -> SST de la zona. */
  timeline(nodeId: string) { return this.json<{ node_id: string; steps: any[] }>(`/nodes/${nodeId}/timeline`); }
  /** Replay verificable de eventos en tiempo real (ruta fuera del prefijo del gemelo). */
  async replay(topic: string, afterSequence: number, limit = 100): Promise<any[]> {
    const token = this.token, authVersion = this.authVersion;
    const r = await fetch(uncachedUrl(`${this.base.replace(/\/$/, "")}/api/v1/realtime/events?topic=${encodeURIComponent(topic)}&after_sequence=${afterSequence}&limit=${limit}`), { cache: "no-store", headers: { Authorization: `Bearer ${token}` } });
    if (!r.ok) {
      const body = await r.text().catch(() => "");
      if (authVersion !== this.authVersion) throw new ApiError(409, "/realtime/events", "Superseded request", authVersion);
      throw new ApiError(r.status, "/realtime/events", body, authVersion);
    }
    if (authVersion !== this.authVersion) throw new ApiError(409, "/realtime/events", "Superseded request", authVersion);
    return (await r.json()).events;
  }
  /** Salud por GlobalId IFC (un solo pedido para teñir todo el modelo). */
  healthMap() { return this.json<{ global_id: string; node_id: string; name: string; node_type: string; health_score: number | null; health_severity: string | null; open_anomalies: number; worst_severity: string | null }[]>("/bim/health-map"); }
  graph() { return this.json<{ nodes: any[]; edges: any[] }>("/graph"); }
  /** Enlaza el GUID IFC de un elemento de la geometría con un nodo operativo del gemelo (equipo con telemetría/anomalías). */
  linkElement(globalId: string, nodeId: string) {
    return this.postJson("/bindings", { node_id: nodeId, identifier_system: "IFC", identifier_type: "GUID", identifier: globalId });
  }
  overview() { return this.json("/overview"); }
  generateDesignDraft(body: {
    project_type: "casa" | "edificio" | "conjunto_residencial" | "conjunto_casas" | "conjunto_edificios" | "empresa" | "fabrica" | "almacen" | "nave" | "hotel" | "centro_comercial" | "local_comercial";
    mode: "modular" | "reticular" | "hybrid";
    floors: number;
    floor_elevations_m: number[];
    width_m: number;
    depth_m: number;
    bedrooms: number;
    bathrooms: number;
    quantity: number;
    patio: boolean;
    stairs: boolean;
  }): Promise<Blob> {
    return this.req("/bim/design/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then((response) => response.blob());
  }
  recordProfessionalValidation(body: {
    project_id: string;
    deliverable_id: string;
    deliverable_version: string;
    content_sha256: string;
    professional_name: string;
    professional_id: string;
    discipline: string;
    jurisdiction: string;
    scope: string;
    criteria: string;
    conditions?: string | null;
    status: "VALIDATED" | "VALIDATED_WITH_CONDITIONS" | "REJECTED";
    review_date: string;
    valid_until?: string | null;
    signature_reference: string;
  }): Promise<{ status: string; tenant_id: string; professional_validation: unknown; warning: string }> {
    return this.postJson("/bim/design/professional-validation", body);
  }
  anomalies(limit = 50) { return this.json(`/anomalies?status=open&limit=${limit}`); }
  modelVersions() { return this.json<any[]>("/model-versions"); }
  async modelFile(id: string) { return new Uint8Array(await (await this.req(`/model-versions/${id}/file`)).arrayBuffer()); }
  structuralReadiness(modelVersionId: string): Promise<StructuralReadinessReport> {
    return this.json<StructuralReadinessReport>(`/model-versions/${encodeURIComponent(modelVersionId)}/structural-readiness`);
  }
  structuralDesignDraft(input: StructuralDesignRequest): Promise<StructuralDesignDraft> {
    return this.req(
      "/designs",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      },
      "structural-design-v2",
    ).then((response) => response.json());
  }
  structuralDesignDrafts(): Promise<StructuralDesignSummary[]> {
    return this.req("/designs", {}, "structural-design-v2").then((response) => response.json());
  }
  structuralDesignArtifact(designId: string, artifact: "dxf" | "memo"): Promise<Blob> {
    return this.req(
      `/designs/${encodeURIComponent(designId)}/${artifact}`,
      {},
      "structural-design-v2",
    ).then((response) => response.blob());
  }
  async downloadConstructionReport(format: "details" | "xlsx", modelVersionId: string): Promise<Blob> {
    const filename = format === "details" ? "download-details.html" : "download.xlsx";
    const query = new URLSearchParams({ model_version_id: modelVersionId });
    const response = await this.req(`/construction/${filename}?${query}`, {}, "reports");
    return response.blob();
  }
  lookup(globalId: string) { return this.json(`/bim/lookup?global_id=${encodeURIComponent(globalId)}`); }
  nodeDetail(id: string) { return this.json(`/nodes/${id}/detail`); }
  series(pointId: string, minutes = 120) { return this.json<any[]>(`/points/${pointId}/series?minutes=${minutes}`); }
  importIfc(content: string, filename: string): Promise<IfcImportResult> {
    const key = filename.replace(/\.ifc$/i, "").slice(0, 60) || "modelo";
    return this.postJson<IfcImportResult>("/bim/ifc/import", { content, model_key: key, version: new Date().toISOString().slice(0, 19), materialize_nodes: true, filename });
  }
  conversionCapabilities(): Promise<ConversionCapabilities> {
    return this.json<ConversionCapabilities>("/bim/conversion/capabilities");
  }
  convertDwg(file: File) {
    return this.req("/bim/dwg/convert", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream", "X-Filename": file.name },
      body: file,
    });
  }
  convertDxfToIfc(
    file: Blob,
    filename: string,
    pro = false,
    unitOverride: DxfUnitOverride = "header",
    roofConfiguration: DxfRoofConfiguration = "none",
    unitSelectionMode: DxfUnitSelectionMode = "manual",
  ): Promise<DxfToIfcConversion> {
    const query = new URLSearchParams();
    if (pro) query.set("pro", "true");
    if (pro && unitOverride !== "header") query.set("unit_override", unitOverride);
    if (pro) query.set("roof_configuration", roofConfiguration);
    if (pro) query.set("unit_selection_mode", unitSelectionMode);
    const parameters = query.toString();
    const suffix = parameters ? `?${parameters}` : "";
    return this.req(`/bim/dxf/to-ifc${suffix}`, {
      method: "POST",
      headers: { "Content-Type": "application/dxf", "X-Filename": filename },
      body: file,
    }).then((response) => response.json());
  }
  createTakeoffRun(
    modelVersionId: string,
    cdeDocumentId: string,
    rulesetVersion: string,
    idempotencyKey: string,
  ): Promise<TakeoffRunAccepted> {
    return this.req("/takeoffs/runs", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({
        model_version_id: modelVersionId,
        cde_document_id: cdeDocumentId,
        ruleset_version: rulesetVersion,
      }),
    }).then((response) => response.json());
  }
  takeoffRun(runId: string): Promise<TakeoffRunStatus> {
    return this.json<TakeoffRunStatus>(`/takeoffs/runs/${encodeURIComponent(runId)}`);
  }
  async downloadTakeoffReport(runId: string, format: "xlsx" | "html"): Promise<Blob> {
    const query = new URLSearchParams({ format });
    return (await this.req(`/takeoffs/runs/${encodeURIComponent(runId)}/report?${query}`)).blob();
  }
  async bimProViewer(conversionId: string): Promise<Blob> {
    return (await this.req(`/bim/conversions/${encodeURIComponent(conversionId)}/viewer`)).blob();
  }
  async bimProViewerForModel(modelVersionId: string): Promise<Blob> {
    return (await this.req(
      `/bim/models/${encodeURIComponent(modelVersionId)}/viewer`,
    )).blob();
  }
  analyzeDxf(file: Blob, filename: string): Promise<SignedCadAgentAnalysis> {
    return this.req("/bim/cad/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/dxf", "X-Filename": filename },
      body: file,
    }).then((response) => response.json());
  }
  attachCadAgentAnalysis(
    conversionId: string,
    analysis: SignedCadAgentAnalysis,
  ): Promise<{ conversion_id: string; report: DxfToIfcConversion["report"] }> {
    return this.req(`/bim/conversions/${encodeURIComponent(conversionId)}/cad-analysis`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        integrity_payload: analysis.integrity_payload,
        integrity_signature: analysis.integrity_signature,
      }),
    }).then((response) => response.json());
  }
  preflightDxf(file: Blob, filename: string): Promise<DxfPreflightReport> {
    return this.req("/bim/dxf/preflight", {
      method: "POST",
      headers: { "Content-Type": "application/dxf", "X-Filename": filename },
      body: file,
    }).then((response) => response.json());
  }
  constructionMaterials(country: "CO" | "PE", search = ""): Promise<ConstructionMaterial[]> {
    const query = new URLSearchParams({ country_code: country });
    if (search.trim()) query.set("search", search.trim());
    return this.constructionJson(`/materials?${query}`);
  }
  createConstructionMaterial(body: { country_code: "CO" | "PE"; code: string; name: string; category: string; unit: string }): Promise<{ id: string }> {
    return this.constructionWrite<{ id: string }>("/materials", "POST", body);
  }
  setMaterialSelection(modelId: string, globalId: string, body: { material_id?: string; not_applicable?: boolean }): Promise<MaterialSelection> {
    return this.constructionWrite<MaterialSelection>(
      `/models/${encodeURIComponent(modelId)}/elements/${encodeURIComponent(globalId)}/material-selection`,
      "PUT",
      body,
    );
  }
  materialSelections(modelId: string): Promise<MaterialSelection[]> {
    return this.constructionJson(`/models/${encodeURIComponent(modelId)}/material-selections`);
  }
  importMaterialPrices(filename: string, contentBase64: string, dryRun: boolean): Promise<ConstructionImportResult> {
    return this.constructionWrite<ConstructionImportResult>("/materials/import", "POST", { filename, content_base64: contentBase64, dry_run: dryRun });
  }
  importCostIndices(filename: string, contentBase64: string, dryRun: boolean): Promise<ConstructionImportResult> {
    return this.constructionWrite<ConstructionImportResult>("/cost-indices/import", "POST", { filename, content_base64: contentBase64, dry_run: dryRun });
  }
  costIndices(country: "CO" | "PE"): Promise<ConstructionCostIndex[]> {
    return this.constructionJson<ConstructionCostIndex[]>(`/cost-indices?country_code=${country}`);
  }
  estimateMaterialTax(materialId: string, observationId: string, companyId = ""): Promise<MaterialTaxEstimate> {
    const query = companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
    return this.constructionJson<MaterialTaxEstimate>(
      `/materials/${encodeURIComponent(materialId)}/price-observations/${encodeURIComponent(observationId)}/tax-estimate${query}`,
    );
  }
}
export class ApiError extends Error {
  constructor(public status: number, public path: string, public body: string, public authVersion: number | null = null) {
    super(`${status} ${path} ${body.slice(0, 160)}`);
  }
}
export const sevColor = (s?: string | null): number => ({ critical: 0xe5484d, high: 0xe5484d, medium: 0xf0b429, warning: 0xf0b429, low: 0xf0b429 } as Record<string, number>)[(s || "").toLowerCase()] ?? 0x2fbf71;
