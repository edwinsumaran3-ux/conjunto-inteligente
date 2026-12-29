// @vitest-environment node
import { describe, it, expect, vi, afterEach } from "vitest";
import { Api, ApiError, sevColor } from "./api";

const mockFetch = (status: number, body: unknown) => vi.fn(async (_u: string, _i?: RequestInit) => new Response(JSON.stringify(body), { status }));
afterEach(() => vi.unstubAllGlobals());

describe("cliente del API del gemelo", () => {
  it("consulta las capacidades CAD del entorno con autenticación", async () => {
    const f = mockFetch(200, {
      converter_available: false,
      dxf_to_ifc_enabled: false,
      dwg_to_dxf_enabled: false,
      cad_agent_configured: false,
      reason: "not_configured",
    });
    vi.stubGlobal("fetch", f);

    const result = await new Api("http://x", "tok").conversionCapabilities();

    expect(new URL(f.mock.calls[0][0] as string).pathname).toBe("/api/v1/digital-twin/bim/conversion/capabilities");
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(result.reason).toBe("not_configured");
    expect(result.dxf_to_ifc_enabled).toBe(false);
    expect(result.cad_agent_configured).toBe(false);
  });

  it("envía el DWG en bruto al conversor experimental y conserva la respuesta DXF", async () => {
    const file = new File(["dwg-content"], "torre.dwg");
    const response = new Response("dxf-content", { status: 200, headers: { "X-Conversion-Warnings": "2" } });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response); vi.stubGlobal("fetch", f);
    const result = await new Api("http://x", "tok").convertDwg(file);
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("http://x/api/v1/digital-twin/bim/dwg/convert");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(file);
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/octet-stream");
    expect(new Headers(init?.headers).get("X-Filename")).toBe("torre.dwg");
    expect(await result.text()).toBe("dxf-content");
    expect(result.headers.get("X-Conversion-Warnings")).toBe("2");
  });
  it("envía un DXF al proxy autenticado de análisis CAD local", async () => {
    const file = new Blob(["0\nEOF\n"], { type: "application/dxf" });
    const f = mockFetch(200, {
      request_id: "r1",
      status: "analysis-only",
      integrity_payload: "signed-payload",
      integrity_signature: "signed",
      source: { filename: "plan.dxf", sha256: "a".repeat(64), entity_count: 0, units: "unspecified", warnings: [] },
      agents: [{
        agent: "cad_drawing_analyst",
        label: "Analista CAD",
        status: "analysis-only",
        requires_human_review: true,
        report: "Evidencia revisada.",
        provider: "test",
        model: null,
      }],
      warnings: [],
      ifc_generated: false,
    });
    vi.stubGlobal("fetch", f);
    const result = await new Api("http://x", "tok").analyzeDxf(file, "plan.dxf");

    const [url, init] = f.mock.calls[0];
    expect(url).toBe("http://x/api/v1/digital-twin/bim/cad/analyze");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(file);
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/dxf");
    expect(new Headers(init?.headers).get("X-Filename")).toBe("plan.dxf");
    expect(new Headers(init?.headers).has("Authorization")).toBe(true);
    expect(result.ifc_generated).toBe(false);
  });
  it("adjunta los informes de agentes al reporte persistido de la conversión", async () => {
    const analysis = {
      request_id: "r1",
      status: "analysis-only" as const,
      integrity_payload: "signed-payload",
      integrity_signature: "signed",
      source: { filename: "plan.dxf", sha256: "a".repeat(64), entity_count: 1, units: "metres", warnings: [] },
      agents: [],
      warnings: [],
      ifc_generated: false as const,
    };
    const f = mockFetch(200, { conversion_id: "c1", report: { cad_agent_analysis: analysis } });
    vi.stubGlobal("fetch", f);

    await new Api("http://x", "tok").attachCadAgentAnalysis("c1", analysis);

    const [url, init] = f.mock.calls[0];
    expect(url).toBe("http://x/api/v1/digital-twin/bim/conversions/c1/cad-analysis");
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(String(init?.body))).toEqual({
      integrity_payload: analysis.integrity_payload,
      integrity_signature: analysis.integrity_signature,
    });
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json");
  });
  it("solicita la auditoría estructural del IFC seleccionado con su identificador codificado", async () => {
    const report = {
      report_version: "structural-readiness-v2",
      filename: "casa.ifc",
      schema: "IFC4",
      project_name: "Casa",
      analyzed_at: "2026-12-13T00:00:00Z",
      status: "PRELIMINARY_REVIEW_REQUIRED",
      inventory: { columns: 0 },
      coverage: { structural_element_count: 0, elements_with_quantities: 0, elements_with_materials: 0 },
      entity_type_counts: {},
      checks: [],
      disclaimer: "No calcula.",
    };
    const f = mockFetch(200, report);
    vi.stubGlobal("fetch", f);

    const result = await new Api("http://x", "tok").structuralReadiness("model/id");

    const requestUrl = new URL(f.mock.calls[0][0] as string);
    expect(requestUrl.pathname).toBe("/api/v1/digital-twin/model-versions/model%2Fid/structural-readiness");
    expect(requestUrl.searchParams.has("_request")).toBe(true);
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(result.status).toBe("PRELIMINARY_REVIEW_REQUIRED");
  });
  it("crea borradores estructurales en el namespace autenticado y descarga sus artefactos", async () => {
    const draft = {
      design_id: "design-1",
      project_id: "abababab-abab-abab-abab-abababababab",
      revision: "R0",
      status: "DRAFT",
      artifact_sha256: "a".repeat(64),
      report: {
        code: "ACI318-19 + ASCE7-22 (preliminar)",
        implemented_preliminary_checks_pass: true,
        beams: [],
        columns: [],
        footings: [],
        mep_conflicts: [],
        warnings: [],
      },
      artifacts: { dxf: "/dxf", memo: "/memo", verify: "/verify" },
      professional_validation: {
        endpoint: "/api/v1/digital-twin/bim/design/professional-validation",
        project_id: "abababab-abab-abab-abab-abababababab",
        deliverable_id: "design-1",
        deliverable_version: "R0",
        content_sha256: "a".repeat(64),
      },
      professional_validation_required: true,
      construction_authorized: false,
    };
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify(draft), { status: 201 }))
      .mockResolvedValueOnce(new Response("dxf-content", { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify([{
        id: "design-1",
        project_id: draft.project_id,
        revision: "R0",
        status: "DRAFT",
        artifact_sha256: "a".repeat(64),
        created_at: "2026-01-01T00:00:00Z",
      }]), { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("http://x", "tok");

    const result = await api.structuralDesignDraft({
      project_id: draft.project_id,
      revision: "R0",
      code: "ACI318-19 + ASCE7-22 (preliminar)",
      material: { concrete_fc_mpa: 28, steel_fy_mpa: 420, soil_bearing_kpa: 150 },
      loads: { dead_load_kpa: 4.8, live_load_kpa: 2.4, roof_live_load_kpa: 0.96 },
      grid: { nx: 2, ny: 2, dx_m: 6, dy_m: 6, floors: 3 },
      columns: [{ id: "C00", height_m: 3, section: "0.40x0.40", axial_load_kn: 500 }],
    });
    const [createUrl, createInit] = f.mock.calls[0];
    expect(createUrl).toBe("http://x/api/v1/structural-design-v2/designs");
    expect(createInit?.method).toBe("POST");
    expect(new Headers(createInit?.headers).get("Authorization")).toBe("Bearer tok");
    expect(JSON.parse(createInit?.body as string)).toMatchObject({ project_id: draft.project_id, grid: { nx: 2, ny: 2 } });
    expect(result.construction_authorized).toBe(false);

    const artifact = await api.structuralDesignArtifact("design/1", "dxf");
    const artifactUrl = new URL(f.mock.calls[1][0] as string);
    expect(artifactUrl.pathname).toBe("/api/v1/structural-design-v2/designs/design%2F1/dxf");
    expect(artifactUrl.searchParams.has("_request")).toBe(true);
    expect(new Headers(f.mock.calls[1][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(await artifact.text()).toBe("dxf-content");

    const savedDrafts = await api.structuralDesignDrafts();
    const listUrl = new URL(f.mock.calls[2][0] as string);
    expect(listUrl.pathname).toBe("/api/v1/structural-design-v2/designs");
    expect(new Headers(f.mock.calls[2][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(savedDrafts[0].status).toBe("DRAFT");
  });
  it("solicita el preanálisis autenticado antes de convertir el DXF", async () => {
    const report = {
      report_version: "dxf-preflight-v1",
      status: "NEEDS_REVIEW",
      source: { filename: "plan.dxf", sha256: "a".repeat(64), dxf_version: "AC1032", entity_count_modelspace: 12, units_code: 4, units_name: "millimetres", coordinate_bounds: null },
      unit_analysis: { status: "NEEDS_REVIEW", reason: "La escala declarada contradice las cotas.", header_factor_to_meters: 0.001, dimension_count: 2, dimension_values_median_drawing_units: 2.6, hypotheses: [], recommended_unit: "m", recommendation_reason: "Las cotas favorecen m.", alternative_hypothesis: null },
      layer_analysis: { layers: [], ambiguous_layer_names: ["A-PUERTASVENTANAS"], ambiguous_entity_count: 4, ambiguous_entities: [], ambiguous_entities_truncated: false },
      discipline_coverage: { structure: { status: "NOT_DETECTED", layer_name_matches: [], note: "No certifica ausencia." } },
      blocking_issues: ["UNIT_INTERPRETATION_NEEDS_CONFIRMATION"],
      warnings: [],
    };
    const f = mockFetch(200, report);
    vi.stubGlobal("fetch", f);
    const file = new Blob(["dxf-content"], { type: "application/dxf" });
    const result = await new Api("http://x", "tok").preflightDxf(file, "plan.dxf");

    expect(f.mock.calls[0][0]).toBe("http://x/api/v1/digital-twin/bim/dxf/preflight");
    expect(f.mock.calls[0][1]?.body).toBe(file);
    expect(new Headers(f.mock.calls[0][1]?.headers).get("X-Filename")).toBe("plan.dxf");
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(result.unit_analysis.status).toBe("NEEDS_REVIEW");
    expect(result.unit_analysis.recommended_unit).toBe("m");
  });
  it("envía el DXF al conversor IFC y conserva el identificador del modelo", async () => {
    const response = new Response(JSON.stringify({
      conversion_id: "conversion-1",
      model_version_id: "model-1",
      cde_document_id: "document-1",
      filename: "plan.ifc",
      sha256: "a".repeat(64),
      size_bytes: 100,
      entity_count: 20,
      viewer_url: "/api/v1/digital-twin/bim/conversions/conversion-1/viewer",
      report: {
        status: "DRAFT",
        quality: "REVIEW_REQUIRED",
        source_entity_count: 30,
        converted_entity_count: 20,
        geometry_validation_failures: 10,
        warnings: [],
      },
      idempotent: false,
    }), { status: 201, headers: { "Content-Type": "application/json" } });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", f);

    const result = await new Api("http://x", "tok").convertDxfToIfc(new Blob(["dxf"]), "plan.dxf", true);

    expect(result.model_version_id).toBe("model-1");
    expect(f.mock.calls[0][0]).toBe("http://x/api/v1/digital-twin/bim/dxf/to-ifc?pro=true&roof_configuration=none&unit_selection_mode=manual");
    expect(new Headers(f.mock.calls[0][1]?.headers).get("X-Filename")).toBe("plan.dxf");
  });
  it("incluye la configuración de losas en la conversión y distingue la escala seleccionada", async () => {
    const response = new Response(JSON.stringify({ conversion_id: "c", model_version_id: "m" }), {
      status: 201,
      headers: { "Content-Type": "application/json" },
    });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", f);

    await new Api("http://x", "tok").convertDxfToIfc(
      new Blob(["dxf"]),
      "casa.dxf",
      true,
      "mm",
      "residential-slabs-015",
      "automatic",
    );

    expect(f.mock.calls[0][0]).toBe(
      "http://x/api/v1/digital-twin/bim/dxf/to-ifc?pro=true&unit_override=mm&roof_configuration=residential-slabs-015&unit_selection_mode=automatic",
    );
  });
  it("permite proponer losas entre niveles junto con cubierta a dos aguas", async () => {
    const response = new Response(JSON.stringify({ conversion_id: "c", model_version_id: "m" }), {
      status: 201,
      headers: { "Content-Type": "application/json" },
    });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", f);

    await new Api("http://x", "tok").convertDxfToIfc(
      new Blob(["dxf"]),
      "cs05.dxf",
      true,
      "m",
      "residential-slabs-015-pitched",
      "automatic",
    );

    expect(f.mock.calls[0][0]).toBe(
      "http://x/api/v1/digital-twin/bim/dxf/to-ifc?pro=true&unit_override=m&roof_configuration=residential-slabs-015-pitched&unit_selection_mode=automatic",
    );
  });
  it("importa IFC y devuelve las referencias CDE necesarias para el takeoff", async () => {
    const f = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({
      model_version_id: "model-1",
      cde_document_id: "document-1",
      schema: "IFC4",
      entity_count: 240,
      relation_count: 310,
      materialized_nodes: 230,
      sha256: "a".repeat(64),
    }), { status: 201 }));
    vi.stubGlobal("fetch", f);

    const imported = await new Api("http://x", "tok").importIfc("ISO-10303-21;", "CS05.ifc");

    expect(imported.model_version_id).toBe("model-1");
    expect(imported.cde_document_id).toBe("document-1");
    expect(imported.sha256).toBe("a".repeat(64));
    expect(JSON.parse(f.mock.calls[0][1]?.body as string)).toMatchObject({
      content: "ISO-10303-21;",
      filename: "CS05.ifc",
      model_key: "CS05",
      materialize_nodes: true,
    });
  });
  it("encola el takeoff presupuestal con reglaset e idempotencia y descarga sus informes", async () => {
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        run_id: "run-1",
        status: "queued",
        status_url: "/api/v1/digital-twin/takeoffs/runs/run-1",
        input_sha256: "a".repeat(64),
        idempotent_replay: false,
      }), { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        id: "run-1",
        status: "completed_with_warnings",
        costing_status: "DIAGNOSTIC_PROPOSED",
        summary: { budget: { priced_lines: 20 } },
        error_code: null,
      }), { status: 200 }))
      .mockResolvedValueOnce(new Response("report", { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("http://x", "tok");

    const accepted = await api.createTakeoffRun("model-1", "document-1", "cs05-diagnostic-v1", "cs05-model-1-hash");
    const status = await api.takeoffRun(accepted.run_id);
    const report = await api.downloadTakeoffReport(accepted.run_id, "html");

    expect(accepted.status).toBe("queued");
    expect(JSON.parse(f.mock.calls[0][1]?.body as string)).toEqual({
      model_version_id: "model-1",
      cde_document_id: "document-1",
      ruleset_version: "cs05-diagnostic-v1",
    });
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Idempotency-Key")).toBe("cs05-model-1-hash");
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(status.costing_status).toBe("DIAGNOSTIC_PROPOSED");
    expect(new URL(String(f.mock.calls[2][0])).searchParams.get("format")).toBe("html");
    expect(await report.text()).toBe("report");
  });
  it("descarga el visor BIM Pro con autenticación", async () => {
    const response = new Response("<!doctype html><title>BIM Pro</title>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", f);

    const result = await new Api("http://x", "tok").bimProViewer("conversion-1");

    expect(f.mock.calls[0][0]).toMatch(
      /^http:\/\/x\/api\/v1\/digital-twin\/bim\/conversions\/conversion-1\/viewer\?_request=/,
    );
    expect(new Headers(f.mock.calls[0][1]?.headers).has("Authorization")).toBe(true);
    expect(await result.text()).toContain("BIM Pro");
  });
  it("descarga el visor de la última conversión del modelo seleccionado", async () => {
    const response = new Response("<!doctype html><title>BIM Pro</title>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    });
    const f = vi.fn<typeof fetch>().mockResolvedValue(response);
    vi.stubGlobal("fetch", f);

    const result = await new Api("http://x", "tok").bimProViewerForModel("model-1");

    expect(f.mock.calls[0][0]).toMatch(
      /^http:\/\/x\/api\/v1\/digital-twin\/bim\/models\/model-1\/viewer\?_request=/,
    );
    expect(new Headers(f.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer tok");
    expect(await result.text()).toContain("BIM Pro");
  });
  it("descarga el informe del modelo seleccionado con autenticación", async () => {
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response("<html>detalle</html>", { status: 200 }))
      .mockResolvedValueOnce(new Response("xlsx", { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("http://x", "tok");

    const details = await api.downloadConstructionReport("details", "model-1");
    const workbook = await api.downloadConstructionReport("xlsx", "model-1");

    expect(await details.text()).toContain("detalle");
    expect(await workbook.text()).toBe("xlsx");
    expect(new URL(String(f.mock.calls[0][0])).pathname).toBe(
      "/api/v1/reports/construction/download-details.html",
    );
    expect(new URL(String(f.mock.calls[1][0])).pathname).toBe(
      "/api/v1/reports/construction/download.xlsx",
    );
    expect(new URL(String(f.mock.calls[0][0])).searchParams.get("model_version_id")).toBe("model-1");
    expect(new URL(String(f.mock.calls[1][0])).searchParams.get("model_version_id")).toBe("model-1");
    for (const [, init] of f.mock.calls) {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer tok");
    }
  });
  it("enlaza un GUID IFC con un equipo: POST /bindings con el cuerpo exacto que exige el API", async () => {
    const f = mockFetch(201, { id: "b1" }); vi.stubGlobal("fetch", f);
    await new Api("http://x", "tok").linkElement("3tQ5UgSD11VOwa7ZfyDW$n", "node-1");
    const [url, init] = f.mock.calls[0]; expect(url).toBe("http://x/api/v1/digital-twin/bindings"); expect(init!.method).toBe("POST");
    expect(init!.cache).toBe("no-store");
    expect(JSON.parse(init!.body as string)).toEqual({ node_id: "node-1", identifier_system: "IFC", identifier_type: "GUID", identifier: "3tQ5UgSD11VOwa7ZfyDW$n" });
    expect((init!.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });
  it("login válido: devuelve el token para validarlo antes de guardarlo como sesión", async () => {
    const f = mockFetch(200, { access_token: "jwt-123" }); vi.stubGlobal("fetch", f); const a = new Api("", "");
    expect(await a.login("t1", "a@b.co", "Clave-123456")).toBe("jwt-123"); expect(a.token).toBe("");
    expect(JSON.parse(f.mock.calls[0][1]!.body as string)).toEqual({ email: "a@b.co", password: "Clave-123456", tenant_id: "t1" });
  });
  it("envía exactamente el token emitido por login al validar el endpoint protegido", async () => {
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify({ access_token: "issued-token" }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ nodes_total: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("", "");
    api.token = await api.login("tenant-1", "user@example.com", "clave-segura");
    await api.overview();

    expect(new Headers(f.mock.calls[1][1]?.headers).get("Authorization")).toBe("Bearer issued-token");
    expect(f.mock.calls[1][1]?.cache).toBe("no-store");
  });
  it("credenciales incorrectas no establecen una sesión", async () => {
    const f = mockFetch(401, { detail: { code: "AUTH_INVALID" } }); vi.stubGlobal("fetch", f);
    const api = new Api("", "");
    await expect(api.login("t1", "a@b.co", "incorrecta")).rejects.toMatchObject({ status: 401, path: "/auth/login" });
    expect(api.token).toBe("");
  });
  it("un token vencido produce un 401 explícito y no se renueva de forma implícita", async () => {
    vi.stubGlobal("fetch", mockFetch(401, { detail: "Invalid access token" }));
    const api = new Api("", "expired-token");
    await expect(api.overview()).rejects.toMatchObject({ status: 401, authVersion: api.authVersion });
  });
  it("permite reconectar con un token que vuelve a validar el endpoint protegido", async () => {
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify({ nodes_total: 1 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ nodes_total: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("", "valid-token");
    await expect(api.overview()).resolves.toMatchObject({ nodes_total: 1 });
    await expect(api.overview()).resolves.toMatchObject({ nodes_total: 1 });
    expect(f).toHaveBeenCalledTimes(2);
    expect(f.mock.calls[0][0]).not.toBe(f.mock.calls[1][0]);
  });
  it("los errores del API no se tragan: ApiError con estado y ruta", async () => {
    vi.stubGlobal("fetch", mockFetch(404, { detail: "NO_TWIN_NODE_FOR_GLOBAL_ID" }));
    await expect(new Api("", "t").lookup("zzz")).rejects.toMatchObject({ status: 404, path: "/bim/lookup?global_id=zzz" }); await expect(new Api("", "t").lookup("zzz")).rejects.toBeInstanceOf(ApiError);
  });
  it("cada GET autenticado usa una URL distinta para no reutilizar respuestas de sesiones anteriores", async () => {
    const f = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify({ nodes_total: 1 }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ nodes_total: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", f);
    const api = new Api("", "session-token");
    await api.overview();
    await api.overview();

    expect(f.mock.calls[0][0]).not.toBe(f.mock.calls[1][0]);
    expect(new URL(String(f.mock.calls[0][0]), "http://localhost").pathname).toBe("/api/v1/digital-twin/overview");
    expect(new URL(String(f.mock.calls[0][0]), "http://localhost").searchParams.has("_request")).toBe(true);
  });
  it("descarta respuestas antiguas cuando ya se inició una sesión nueva", async () => {
    let resolveResponse!: (response: Response) => void;
    const f = vi.fn<typeof fetch>(() => new Promise((resolve) => { resolveResponse = resolve; }));
    vi.stubGlobal("fetch", f);
    const api = new Api("", "old-session");
    const request = api.overview();
    const oldVersion = api.authVersion;

    api.token = "new-session";
    resolveResponse(new Response(JSON.stringify({ detail: "Invalid access token" }), { status: 401 }));

    await expect(request).rejects.toMatchObject({ status: 409, authVersion: oldVersion });
    expect(api.authVersion).not.toBe(oldVersion);
  });
  it("el GlobalId se codifica en la URL (el '$' y '_' de los GUID IFC)", async () => {
    const f = mockFetch(200, {}); vi.stubGlobal("fetch", f); await new Api("", "t").lookup("3tQ5Ug$n/x");
    expect(String(f.mock.calls[0][0])).toContain("global_id=3tQ5Ug%24n%2Fx");
  });
  it("consulta materiales por país en el endpoint de construcción autenticado", async () => {
    const f = mockFetch(200, []); vi.stubGlobal("fetch", f);
    await new Api("http://x", "tok").constructionMaterials("PE", "cemento");
    const [url, init] = f.mock.calls[0];
    expect(new URL(String(url)).pathname).toBe("/api/v1/construction/materials");
    expect(new URL(String(url)).searchParams.get("country_code")).toBe("PE");
    expect(new URL(String(url)).searchParams.get("search")).toBe("cemento");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer tok");
  });
  it("guarda material o No aplica mediante la ruta persistente del modelo", async () => {
    const f = mockFetch(200, { not_applicable: true }); vi.stubGlobal("fetch", f);
    await new Api("http://x", "tok").setMaterialSelection("model-1", "3tQ5Ug$n/x", { not_applicable: true });
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("http://x/api/v1/construction/models/model-1/elements/3tQ5Ug%24n%2Fx/material-selection");
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(init?.body as string)).toEqual({ not_applicable: true });
  });
  it("envía archivos de cotizaciones primero a prevalidación sin guardar", async () => {
    const f = mockFetch(200, { can_import: true }); vi.stubGlobal("fetch", f);
    await new Api("http://x", "tok").importMaterialPrices("supplier.csv", "Y29kZQ==", true);
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("http://x/api/v1/construction/materials/import");
    expect(JSON.parse(init?.body as string)).toMatchObject({
      filename: "supplier.csv",
      content_base64: "Y29kZQ==",
      dry_run: true,
    });
  });
  it("color por severidad: crítico/alto rojo, medio ámbar, sin anomalía verde", () => {
    expect(sevColor("critical")).toBe(0xe5484d); expect(sevColor("high")).toBe(0xe5484d); expect(sevColor("medium")).toBe(0xf0b429); expect(sevColor(null)).toBe(0x2fbf71);
  });
});
