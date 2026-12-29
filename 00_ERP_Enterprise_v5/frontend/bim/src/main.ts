import "./style.css";
import * as THREE from "three";
import { IfcAPI } from "web-ifc";
import { openIfc } from "./ifcGeometry";
import { MEP_DISCIPLINES, MEP_LAYER_COLORS, MepLayer, MepNetwork, summarizeMepLayers } from "./mep";
import { Api, ApiError, CadAgentAnalysis, ConstructionMaterial, ConversionCapabilities, DxfPreflightReport, DxfRoofConfiguration, DxfToIfcConversion, DxfUnitOverride, DxfUnitSelection, DxfUnitSelectionMode, IfcImportResult, MaterialSelection, SignedCadAgentAnalysis, StructuralDesignDraft, StructuralDesignRequest, StructuralDesignSummary, StructuralReadinessReport } from "./api";
import { cadConversionAvailability } from "./conversionAvailability";
import { renderSanitationReportHtml } from "./sanitationReport";
import { Viewer, PickInfo } from "./scene3d";
import { buildViewerHtml } from "./viewerExport";
import { buildSpatialTree, readPsets, TreeNode, countElements, Pset } from "./spatial";
import { TreeView, Health } from "./treeView";
import { GraphView } from "./graphView";
import { buildGraphModel, TwinGraph, TimelineStep, PointInfo, GNode } from "./graph";
import { toView, summarize, LivePoller, humanize, LIVE_TOPICS, LiveEvent } from "./workflow";
import { inspectorHtml, drawSeries, selectionLabelHtml } from "./inspector";
import { $, esc, icon, hydrateIcons, toast, sevClass } from "./ui";
import { AuthAttemptGate, clearAuthSession, readAuthSession, saveAuthSession } from "../../src/authSession";
import { configuredApiBase } from "../../src/apiBase";
import { COMMUNITY_DEMO, COMMUNITY_DEMO_LANDMARKS, COMMUNITY_DEMO_ZONES } from "./communityDemo";
import { selectTakeoffRuleset, TakeoffSelection } from "./takeoffSelection";
import {
  SERVICE_WORKFLOW,
  PROFESSIONAL_REVIEW_REQUIREMENTS,
  validateProfessionalSubmission as validateProfessionalSubmissionForService,
  type BimService,
} from "./serviceWorkflow";

hydrateIcons();
const initialSession = readAuthSession();
const api = new Api(configuredApiBase(), initialSession.token);
const E2E = new URLSearchParams(location.search).has("e2e");
$<HTMLInputElement>("api").value = api.base;
$<HTMLInputElement>("tok").value = api.token;
$<HTMLInputElement>("tenant").value = initialSession.tenantId;
$<HTMLInputElement>("email").value = initialSession.email;
const setMsg = (t: string) => { $("msg").textContent = t; };
let poller: LivePoller | null = null;
let authFailureNotified = false;
let loginPending = false;
let sessionValidated = false;
let conversionCapabilities: ConversionCapabilities | null = null;
let conversionCapabilitiesError: string | null = null;
let activeTakeoff: { modelVersionId: string; runId: string } | null = null;
let activeStructuralDesign: StructuralDesignDraft | null = null;
const authAttempts = new AuthAttemptGate();
let convertedDxfForFile: { source: File; blob: Blob; warningCount: number } | null = null;
function fail(e: unknown) {
  if (e instanceof ApiError && e.authVersion !== null && e.authVersion !== api.authVersion) return;
  if (e instanceof ApiError && e.status === 401 && e.path !== "/auth/login") {
    const failedToken = api.token;
    if (e.authVersion !== api.authVersion) return;
    const hadToken = Boolean(failedToken);
    authAttempts.begin();
    clearAuthSession(failedToken || undefined);
    api.token = "";
    sessionValidated = false;
    conversionCapabilities = null;
    conversionCapabilitiesError = null;
    $<HTMLInputElement>("tok").value = "";
    setSessionUi();
    $("conn-panel").hidden = false;
    $("conn-toggle").setAttribute("aria-expanded", "true");
    poller?.stop();
    poller = null;
    if (!authFailureNotified) {
      const message = hadToken ? "Tu sesión venció. Inicia sesión para continuar." : "Inicia sesión para consultar el gemelo digital.";
      setMsg(message);
      toast(message, "bad", 6000);
      authFailureNotified = true;
      if (!modelLoaded) void loadSelected().then(() => setMsg(message));
    }
    console.error(e);
    return;
  }
  const m = e instanceof ApiError
    ? e.status === 401 && e.path === "/auth/login"
      ? "No se pudo iniciar sesión. Verifica el tenant, el correo y la contraseña."
      : `Error del API: ${e.message}`
    : `Error: ${(e as Error).message}`;
  setMsg(m); toast(m, "bad", 6000); console.error(e);
}

// ================= estado =================
const viewer = new Viewer($<HTMLCanvasElement>("cv"), $("view"));
let ifcApi: IfcAPI | null = null; let modelID = -1; let tree: TreeNode | null = null;
let twinGraph: TwinGraph | null = null; let steps: TimelineStep[] = []; let points: PointInfo[] = [];
let selExpress: number | null = null; let selNodeId: string | null = null; let showIfcNodes = false; let seq = 0;
const health = new Map<string, { node_id: string; name: string; score: number | null; sev: Health | null; anoms: number; worst: string | null }>();
const treeView = new TreeView($("ifc-tree"), (n) => selectTreeNode(n));
const ensureIfc = async () => { if (ifcApi) return ifcApi; ifcApi = new IfcAPI(); ifcApi.SetWasmPath(import.meta.env.BASE_URL, false); await ifcApi.Init(); return ifcApi; };
const loading = (on: boolean, t = "Procesando geometría…") => { $("loading").hidden = !on; $("loading-text").textContent = t; };

// ================= conexión y estado global =================
const connected = () => sessionValidated && !!api.token;
let selectedCadFile: File | null = null;
let generatedDesignDxf: File | null = null;
let selectedDxfUnitOverride: DxfUnitSelection = "auto";
let selectedDxfRoofConfiguration: DxfRoofConfiguration = "none";
let autoCadProcessingAttemptedFor: File | null = null;
let cadProcessingInProgress = false;
let selectedService: BimService = "draft-zero";
function cadAvailability(file: File) {
  return cadConversionAvailability(file.name, connected(), conversionCapabilities, conversionCapabilitiesError);
}
async function refreshConversionCapabilities(isCurrent: () => boolean = () => true) {
  conversionCapabilities = null;
  conversionCapabilitiesError = null;
  try {
    const result = await api.conversionCapabilities();
    if (!isCurrent()) return;
    conversionCapabilities = result;
  } catch (error) {
    if (!isCurrent()) return;
    conversionCapabilitiesError = error instanceof Error ? error.message : String(error);
    console.error(error);
  }
  updateCadConversionButton();
  if (selectedCadFile) renderSelectedCadAvailability(selectedCadFile);
}
function readDxfUnitOverride(): DxfUnitSelection {
  const value = $<HTMLSelectElement>("cad-units").value;
  if (value === "auto" || value === "header" || value === "m" || value === "mm") return value;
  throw new Error("La unidad CAD seleccionada no es válida.");
}
function readDxfRoofConfiguration(): DxfRoofConfiguration {
  const value = $<HTMLSelectElement>("cad-roof").value;
  if (
    value === "pitched"
    || value === "residential-slabs-015"
    || value === "residential-slabs-015-pitched"
    || value === "none"
  ) return value;
  throw new Error("La configuración de losas y cubierta seleccionada no es válida.");
}
function isProfessionalService() {
  return selectedService === "professional-dxf" || selectedService === "professional-ifc";
}

function professionalFilesMissing() {
  const required = [
    "plan-architecture",
    "plan-structural",
    "plan-memo",
    "plan-signature",
  ];
  return required.filter((id) => {
    const input = $(id) as HTMLInputElement;
    return !input.files || input.files.length === 0;
  });
}

function selectService(service: typeof selectedService) {
  selectedService = service;
  document.querySelectorAll<HTMLElement>(".service-card").forEach((card) => {
    const active = card.dataset.service === service;
    card.classList.toggle("active", active);
    card.setAttribute("aria-pressed", String(active));
  });
  $("professional-documentation").hidden = !isProfessionalService();
  const workflow = SERVICE_WORKFLOW[service];
  $("import-description").textContent = workflow.description;
  $("import-title").textContent = workflow.importTitle;
  $("professional-requirements-note").textContent = workflow.classification === "DRAFT_SERVICE"
    ? "En Borrador es una guía: estos datos no son obligatorios y no bloquean IFC ni presupuesto preliminares. Su presencia tampoco significa que el proyecto esté validado."
    : "Completa y adjunta estos datos para preparar la revisión profesional. Registrar el expediente no reemplaza permisos ni autoriza por sí solo la construcción.";
  setMsg(workflow.description);
}

function renderProfessionalRequirements() {
  const list = $("professional-review-requirements");
  list.replaceChildren();
  for (const requirement of PROFESSIONAL_REVIEW_REQUIREMENTS) {
    const item = document.createElement("li");
    const label = document.createElement("strong");
    const detail = document.createElement("span");
    label.textContent = requirement.label;
    detail.textContent = requirement.detail;
    item.append(label, detail);
    list.append(item);
  }
}
renderProfessionalRequirements();

function validateProfessionalSubmission() {
  const errors = validateProfessionalSubmissionForService(
    selectedService,
    {
      credential: $<HTMLInputElement>("professional-copnia").value,
      name: $<HTMLInputElement>("professional-name").value,
      expiry: $<HTMLInputElement>("professional-expiry").value,
      discipline: $<HTMLInputElement>("professional-discipline").value,
      jurisdiction: $<HTMLInputElement>("professional-jurisdiction").value,
      acknowledged: $<HTMLInputElement>("professional-ack").checked,
    },
    professionalFilesMissing(),
  );
  if (errors.length) {
    errors.forEach((message) => toast(message, "bad", 6000));
    return false;
  }
  return true;
}

function updateCadConversionButton() {
  const button = $<HTMLButtonElement>("convert-dwg");
  if (!button) return;
  button.hidden = !selectedCadFile;
  const availability = selectedCadFile ? cadAvailability(selectedCadFile) : null;
  button.disabled = !availability?.enabled || cadProcessingInProgress;
  button.textContent = cadProcessingInProgress
    ? "Procesando CAD…"
    : availability?.enabled
      ? /\.dwg$/i.test(selectedCadFile?.name ?? "") ? "Reintentar DWG → análisis" : "Reintentar análisis DXF"
      : "Conversión no disponible";
  button.title = availability?.enabled
    ? "Reintenta el procesamiento CAD."
    : availability?.message ?? "Selecciona un archivo CAD.";
}
function setSessionUi() {
  const demo = $<HTMLSelectElement>("mv").value === "community";
  const email = readAuthSession().email;
  $("avatar").textContent = demo ? "DM" : email ? email.slice(0, 2).toUpperCase() : "—";
  $("avatar").title = demo ? "Escenario de demostración" : email || "Sin sesión";
  $("conn-label").textContent = connected() ? "Conectado" : demo ? "Solo DEMO" : "Conexión";
  updateCadConversionButton();
}
async function kpis() {
  if ($<HTMLSelectElement>("mv").value === "community") { renderDemoKpis(); return; }
  $("label-sensors").textContent = "Sensores";
  $("label-alerts").textContent = "Alertas";
  $("label-critical").textContent = "Críticas";
  const o = await api.overview(); const k = (v: unknown, l: string, c = "") => `<div class="k ${c}"><b>${esc(v ?? "—")}</b><span>${l}</span></div>`;
  const sev = o.open_anomalies_by_severity ?? {}; const crit = (sev.critical ?? 0) + (sev.high ?? 0), other = o.open_anomalies - crit;
  $("n-sensors").textContent = String(o.points.total); $("n-alerts").textContent = String(Math.max(0, other)); $("n-critical").textContent = String(crit);
  $("kpis").innerHTML = k(o.nodes_total, "Nodos gemelo") + k(o.bim.models, "Modelos BIM") + k(o.bim.entities, "Entidades IFC") + k(`${o.points.good}/${o.points.total}`, "Puntos OK", o.points.good < o.points.total ? "warn" : "") +
    k(`${o.devices.online}/${o.devices.total}`, "Dispositivos en línea") + k(o.open_anomalies, "Anomalías abiertas", o.open_anomalies ? "bad" : "") + k(o.health.avg == null ? "—" : Math.round(o.health.avg), "Salud promedio", o.health.avg != null && o.health.avg < 40 ? "bad" : "") +
    k(`${o.bim.ids_pass}/${o.bim.ids_pass + o.bim.ids_fail}`, "IDS cumplidos", o.bim.ids_fail ? "warn" : "") + k(o.pending_work_requests, "OT pendientes", o.pending_work_requests ? "warn" : "");
}
async function connect(candidateToken = $<HTMLInputElement>("tok").value.trim(), attempt = authAttempts.begin()) {
  if (loginPending && candidateToken !== api.token) return;
  if (!candidateToken) {
    setMsg("Inicia sesión o introduce un token válido para consultar el gemelo digital.");
    $("conn-panel").hidden = false;
    $("conn-toggle").setAttribute("aria-expanded", "true");
    return;
  }
  api.base = $<HTMLInputElement>("api").value.trim();
  sessionValidated = false;
  api.token = candidateToken;
  sessionStorage.setItem("bim.api", api.base);
  $<HTMLInputElement>("tok").value = candidateToken;
  const authVersion = api.authVersion;
  const isCurrent = () => authAttempts.isCurrent(attempt) && api.authVersion === authVersion && api.token === candidateToken;
  try {
    await kpis();
    if (!isCurrent()) return;
    sessionValidated = true;
    await refreshConversionCapabilities(isCurrent);
    if (!isCurrent()) return;
    const previous = readAuthSession();
    saveAuthSession({
      token: candidateToken,
      tenantId: $<HTMLInputElement>("tenant").value.trim() || previous.tenantId,
      email: $<HTMLInputElement>("email").value.trim() || previous.email,
    });
    await refreshModels(!$<HTMLSelectElement>("mv").value);
    if (!isCurrent()) return;
    setSessionUi();
    $("conn-panel").hidden = true;
    $("conn-toggle").setAttribute("aria-expanded", "false");
    if ($<HTMLSelectElement>("mv").value === "community") {
      setMsg("Sesión disponible; el escenario mostrado continúa siendo una simulación local.");
      toast("Conexión disponible · escenario DEMO local", "ok");
      authFailureNotified = false;
      return;
    }
    void autoProcessSelectedCad();
    setMsg("Conectado al gemelo digital.");
    toast("Conectado al gemelo digital", "ok");
    authFailureNotified = false;
    await Promise.all([colorize(), loadGraph(), loadAnoms()]);
    if (isCurrent()) await startLive(attempt, authVersion);
  } catch (e) {
    if (isCurrent()) fail(e);
  }
}
let modelLoaded = false;
function renderDemoKpis() {
  $("n-sensors").textContent = String(COMMUNITY_DEMO.simulatedSensors);
  $("n-alerts").textContent = "2";
  $("n-critical").textContent = "0";
  $("label-sensors").textContent = "Señales DEMO";
  $("label-alerts").textContent = "Alertas DEMO";
  $("label-critical").textContent = "Críticas DEMO";
  const k = (value: string | number, label: string) => `<div class="k"><b>${esc(value)}</b><span>${label}</span></div>`;
  const apartments = COMMUNITY_DEMO.buildings * COMMUNITY_DEMO.floorsPerBuilding * COMMUNITY_DEMO.apartmentsPerFloor;
  const spaces = COMMUNITY_DEMO.basementLevels * COMMUNITY_DEMO.parkingSpacesPerBasement;
  $("kpis").innerHTML =
    k(COMMUNITY_DEMO.buildings, "Edificios · DEMO") +
    k(COMMUNITY_DEMO.floorsPerBuilding, "Pisos por edificio") +
    k(apartments, "Departamentos simulados") +
    k(COMMUNITY_DEMO.basementLevels * COMMUNITY_DEMO.floorsPerBuilding, "Pisos residenciales") +
    k(spaces, "Estacionamientos · B1–B3") +
    k(7, "Zonas de amenidades") +
    k(COMMUNITY_DEMO.cameraFeeds, "Canales de cámara DEMO") +
    k(COMMUNITY_DEMO.simulatedPeople, "Personas representadas") +
    k(COMMUNITY_DEMO.simulatedVehicles, "Vehículos en simulación");
}
function renderDemoNotices() {
  const heading = $("tab-inspector").querySelector("h3.sec");
  if (heading) heading.textContent = "Avisos simulados · DEMO";
  $("anoms").innerHTML = '<div class="row"><span>Ronda virtual del parque · DEMO</span><span class="sev-low">INFO</span></div><div class="row"><span>Acceso principal · monitoreo simulado</span><span class="sev-low">INFO</span></div>';
}
function setDemoLegend(enabled: boolean) {
  const legend = $("view").querySelector(".twin-legend");
  if (!legend) return;
  legend.querySelector("h4")!.textContent = enabled ? "Modo DEMO" : "Gemelo Digital";
  const labels = enabled
    ? ["Geometría paramétrica", "Personas y vehículos animados", "Sin dispositivos físicos", "Sin vínculo BIM/IoT"]
    : ["Operativo", "Alerta", "Crítico (anomalía IoT)", "Sin gemelo enlazado"];
  legend.querySelectorAll<HTMLElement>(".legend-item").forEach((item, index) => {
    const dot = item.querySelector(".dot");
    item.textContent = "";
    if (dot) item.append(dot);
    item.append(` ${labels[index]}`);
  });
}
function showCommunityDemo() {
  $("import-start").hidden = true;
  $("facade-color-controls").hidden = true;
  if (modelID >= 0 && ifcApi) { try { ifcApi.CloseModel(modelID); } catch { /* el modelo pudo cerrarse antes */ } modelID = -1; }
  clearSelection();
  health.clear(); twinGraph = null; steps = []; points = [];
  viewer.setWireframe(false); viewer.setXray(false); viewer.setIsolate(false); viewer.setSection(null);
  press("wire", false); press("xray", false); press("isolate", false); press("section", false);
  $("section-wrap").hidden = true;
  viewer.loadCommunityDemo();
  setDemoLegend(true);
  setSessionUi();
  tree = null;
  treeView.setTree(null);
  $("spatial-title").textContent = "Conjunto DEMO";
  $("tree-count").textContent = "3 edificios";
  $<HTMLInputElement>("tree-search").placeholder = "Filtrar edificio o espacio";
  $("demo-status").hidden = false;
  $("demo-view-wrap").hidden = false;
  $("demo-view").innerHTML = COMMUNITY_DEMO_ZONES.map(({ id, label }) => `<option value="${id}">${esc(label)}</option>`).join("");
  $("mep-layers").hidden = true;
  $("detail").innerHTML = `<div class="empty-state">${icon("cube", 32)}<p>Selecciona un elemento para ver su ficha DEMO. No hay activos físicos vinculados.</p></div>`;
  $("ifc-tree").innerHTML = `<div class="community-catalog">${COMMUNITY_DEMO_LANDMARKS.map((item) =>
    `<button class="facility-btn" type="button" data-demo-zone="${item.zone}" data-demo-category="${esc(item.category)}"><span class="facility-dot"></span><span>${esc(item.label)}</span><small>DEMO</small></button>`).join("")}</div>`;
  renderDemoNotices();
  $("live").innerHTML = '<div class="muted">Actividad local generada para demostración; no son eventos de dispositivos reales.</div>';
  $("wf-summary").innerHTML = "<b>Escenario DEMO</b>Los movimientos y eventos son simulados en este navegador.";
  $("wf-timeline").innerHTML = "";
  graph.setModel([], []);
  $("demo-events").innerHTML = "";
  addDemoEvent("Escenario virtual iniciado · ningún dispositivo físico conectado");
  modelLoaded = true;
  renderDemoKpis();
  setMsg("DEMO local: conjunto residencial paramétrico. Personas, vehículos, cámaras y señales son simulados.");
}

function renderSelectedCadAvailability(cadFile: File) {
  const isDwg = /\.dwg$/i.test(cadFile.name);
  const availability = cadAvailability(cadFile);
  $("import-title").textContent = availability.enabled
    ? isDwg ? "DWG seleccionado · conversión y análisis automáticos" : "DXF seleccionado · análisis automático"
    : isDwg
      ? `DWG seleccionado · ${connected() ? "conversión no disponible" : "disponibilidad por verificar"}`
      : `DXF seleccionado · ${connected() ? "conversión no disponible" : "disponibilidad por verificar"}`;
  $("import-description").textContent = availability.enabled
    ? isDwg
      ? "El DWG pasa a DXF y después a un borrador IFC4 3D. El resultado requiere revisión humana."
      : "El DXF se convierte en un borrador IFC4 3D y se abre en el visor. El resultado requiere revisión humana."
    : availability.message;
  $("cad-file-label").textContent = `Archivo seleccionado: ${cadFile.name}`;
  $("cad-conversion-notice").textContent = availability.enabled
    ? isDwg
      ? "El DWG pasa a DXF y se convierte en IFC4 3D. Al registrar el IFC, se calculan los metrados y se prepara la exportacion en la plantilla SAP de Obra."
      : "El DXF se convierte en IFC4 3D. Al registrar el IFC, se calculan los metrados y se prepara la exportacion en la plantilla SAP de Obra."
    : availability.message;
  if (availability.enabled) {
    if (selectedDxfUnitOverride === "auto") {
      $("cad-conversion-notice").textContent += " Las unidades se evaluarán con cotas y evidencia del DXF; solo se inferirán automáticamente si la evidencia es fuerte.";
    } else if (selectedDxfUnitOverride !== "header") {
      $("cad-conversion-notice").textContent += ` Escala manual para este archivo: 1 unidad = 1 ${selectedDxfUnitOverride}.`;
    }
    if (selectedDxfRoofConfiguration === "residential-slabs-015" || selectedDxfRoofConfiguration === "residential-slabs-015-pitched") {
      $("cad-conversion-notice").textContent += selectedDxfRoofConfiguration === "residential-slabs-015-pitched"
        ? " Se proponen losas entre niveles de 0,15 m y cubierta a dos aguas; sistema, dimensiones y refuerzo requieren validación."
        : " Se generarán losas provisionales de 0,15 m; diseño, especificaciones y refuerzo quedan pendientes.";
    } else if (selectedDxfRoofConfiguration === "none") {
      $("cad-conversion-notice").textContent += " No se inferirán losas ni cubierta.";
    }
  }
  return availability;
}

function showImportStart(cadFile?: File) {
  selectedCadFile = cadFile ?? null;
  selectedDxfUnitOverride = cadFile ? readDxfUnitOverride() : "auto";
  selectedDxfRoofConfiguration = cadFile ? readDxfRoofConfiguration() : "none";
  autoCadProcessingAttemptedFor = null;
  convertedDxfForFile = null;
  $("import-start").hidden = false;
  $("import-default").hidden = Boolean(cadFile);
  $("import-cad-guide").hidden = !cadFile;
  $("cad-agent-results").replaceChildren();
  $("cad-agent-results").hidden = true;
  $("cad-preflight-results").replaceChildren();
  $("cad-preflight-results").hidden = true;
  if (cadFile) {
    const isDwg = /\.dwg$/i.test(cadFile.name);
    const availability = renderSelectedCadAvailability(cadFile);
    $("convert-dwg-status").textContent = "";
    updateCadConversionButton();
    setMsg(availability.enabled ? `${isDwg ? "DWG" : "DXF"} disponible. Iniciando procesamiento…` : availability.message);
    void autoProcessSelectedCad();
  } else {
    $("import-title").textContent = "Primero, selecciona tu archivo CAD";
    $("import-description").textContent = "Selecciona un DXF o DWG para comprobar si la conversión está habilitada en este entorno.";
    setMsg("Carga un DWG/DXF para iniciar el flujo CAD→BIM, o selecciona un IFC si ya tienes el modelo.");
  }
}

async function autoProcessSelectedCad() {
  const file = selectedCadFile;
  if (!file || !connected() || autoCadProcessingAttemptedFor === file) return;
  const availability = cadAvailability(file);
  if (!availability.enabled) {
    $("convert-dwg-status").textContent = availability.message;
    setMsg(availability.message);
    return;
  }
  autoCadProcessingAttemptedFor = file;
  await processSelectedCad();
}

function renderCadAgentResults(analysis: CadAgentAnalysis) {
  const container = $("cad-agent-results");
  container.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = `Análisis de ${analysis.source.filename} · ${analysis.source.entity_count} entidades · unidades ${analysis.source.units}`;
  container.append(heading);
  for (const agent of analysis.agents) {
    const card = document.createElement("article");
    card.className = "cad-agent-report";
    const title = document.createElement("h4");
    title.textContent = agent.label;
    const status = document.createElement("p");
    status.textContent = agent.requires_human_review ? "Borrador · requiere revisión humana" : "Informe";
    const report = document.createElement("pre");
    report.textContent = agent.report || "El agente no devolvió un informe.";
    card.append(title, status, report);
    container.append(card);
  }
  const warnings = [...analysis.source.warnings, ...analysis.warnings];
  if (warnings.length) {
    const warning = document.createElement("p");
    warning.textContent = [...new Set(warnings)].join(" ");
    container.append(warning);
  }
  container.hidden = false;
}

function renderDxfPreflight(report: DxfPreflightReport) {
  const container = $("cad-preflight-results");
  container.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = `Preanálisis ${report.status} · ${report.source.filename} · ${report.source.entity_count_modelspace} entidades`;
  container.append(heading);

  const unit = document.createElement("p");
  const alternative = report.unit_analysis.alternative_hypothesis;
  unit.textContent = `Unidades declaradas: ${report.source.units_name}. ${report.unit_analysis.reason}`
    + (report.unit_analysis.recommended_unit
      ? ` Recomendación automática: ${report.unit_analysis.recommended_unit}. ${report.unit_analysis.recommendation_reason}`
      : "")
    + (alternative
      ? ` Hipótesis alternativa: 1 unidad = ${alternative.factor_to_meters} m (${alternative.interpretation}).`
      : "");
  container.append(unit);

  if (report.layer_analysis.ambiguous_layer_names.length) {
    const ambiguity = document.createElement("p");
    ambiguity.textContent = `Capas ambiguas: ${report.layer_analysis.ambiguous_layer_names.join(", ")} · ${report.layer_analysis.ambiguous_entity_count} entidades requieren revisión.`;
    container.append(ambiguity);
  }

  const missingDisciplines = Object.entries(report.discipline_coverage)
    .filter(([, coverage]) => coverage.status === "NOT_DETECTED")
    .map(([discipline]) => discipline);
  if (missingDisciplines.length) {
    const disciplines = document.createElement("p");
    disciplines.textContent = `No detectadas por evidencia de nombres de capa (no confirma ausencia): ${missingDisciplines.join(", ")}.`;
    container.append(disciplines);
  }

  for (const warningText of report.warnings) {
    const warning = document.createElement("p");
    warning.textContent = warningText;
    container.append(warning);
  }
  container.hidden = false;
}

function renderDxfConversionSummary(report: DxfToIfcConversion["report"]) {
  const container = $("cad-preflight-results");
  const section = document.createElement("section");
  const heading = document.createElement("h3");
  const selectionMode = report.unit_selection_mode === "automatic"
    ? "unidad evaluada automáticamente"
    : report.unit_selection_mode === "declared"
      ? "unidad declarada"
      : "unidad seleccionada manualmente";
  heading.textContent = `Resultado de conversión · ${report.quality} · ${selectionMode}`;
  section.append(heading);

  const classification = report.classification_summary;
  const excludedCount = classification?.excluded_entity_count ?? 0;
  const summary = document.createElement("p");
  summary.textContent = excludedCount
    ? `${excludedCount} entidades excluidas. Motivos: ${Object.entries(classification?.excluded_entity_reason_counts ?? {})
      .map(([reason, count]) => `${reason}: ${count}`).join("; ")}.`
    : "No se reportaron exclusiones de clasificación.";
  section.append(summary);

  const excluded = classification?.excluded_entities ?? [];
  if (excluded.length) {
    const list = document.createElement("ul");
    for (const entity of excluded.slice(0, 20)) {
      const item = document.createElement("li");
      item.textContent = `${entity.handle || "(sin handle)"} · ${entity.entity_type ?? "entidad"} · ${entity.layer ?? "sin capa"} · ${entity.reason}`;
      list.append(item);
    }
    section.append(list);
  }
  if (classification?.excluded_entities_truncated || excludedCount > excluded.length) {
    const note = document.createElement("p");
    note.textContent = "La lista visible está limitada; el informe de conversión conserva el desglose completo disponible.";
    section.append(note);
  }
  const assessment = report.sanitation_assessment;
  if (assessment) {
    const assessmentHeading = document.createElement("h3");
    assessmentHeading.textContent = `Saneamiento: ${assessment.overall_status} · presupuesto contractual: ${assessment.contract_budget_eligibility}`;
    section.append(assessmentHeading);
    const categories = document.createElement("p");
    categories.textContent = `Elementos generados: ${Object.entries(assessment.generated.category_counts)
      .map(([category, count]) => `${category}: ${count}`).join(" · ") || "ninguno"}.`;
    section.append(categories);
    const gapsHeading = document.createElement("h4");
    gapsHeading.textContent = `Pendientes (${assessment.unresolved.gap_count})`;
    section.append(gapsHeading);
    for (const gap of assessment.unresolved.gaps) {
      const item = document.createElement("article");
      const title = document.createElement("strong");
      title.textContent = `${gap.id} · ${gap.severity}`;
      const finding = document.createElement("p");
      finding.textContent = gap.finding;
      const action = document.createElement("p");
      action.textContent = `Acción: ${gap.required_action} Responsable: ${gap.responsible}.`;
      item.append(title, finding, action);
      section.append(item);
    }

    const download = document.createElement("button");
    download.type = "button";
    download.className = "btn small";
    download.textContent = "Descargar informe de saneamiento HTML";
    download.addEventListener("click", () => {
      const html = renderSanitationReportHtml(
        assessment,
        classification?.excluded_entities ?? [],
        classification?.excluded_entities_truncated ?? false,
      );
      const reportBlob = new Blob([html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(reportBlob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${assessment.source.filename?.replace(/\.dxf$/i, "") || "modelo"}-informe-saneamiento.html`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    });
    section.append(download);
  }
  container.append(section);
}

function selectedTakeoffRuleset(filename: string): TakeoffSelection {
  const profile = $<HTMLSelectElement>("cad-budget-profile").value;
  const countryCode = $<HTMLSelectElement>("cad-budget-country").value;
  return selectTakeoffRuleset(filename, profile, countryCode);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function downloadTakeoffArtifact(runId: string, format: "xlsx" | "html"): Promise<void> {
  const blob = await api.downloadTakeoffReport(runId, format);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${format === "xlsx" ? "SAP-Obra" : "informe-IFC"}-${runId}.${format}`;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

function appendTakeoffDownloadButtons(section: HTMLElement, runId: string) {
  for (const format of ["xlsx", "html"] as const) {
    const download = document.createElement("button");
    download.type = "button";
    download.className = "btn small";
    download.textContent = `Descargar ${format === "xlsx" ? "Excel" : "informe HTML"}`;
    download.addEventListener("click", () => {
      void downloadTakeoffArtifact(runId, format).catch(fail);
    });
    section.append(download);
  }
}

async function startConversionTakeoff(
  conversion: DxfToIfcConversion,
  selection: TakeoffSelection,
) {
  if (!conversion.model_version_id || !conversion.cde_document_id || !conversion.sha256) {
    throw new Error("La conversión no devolvió los identificadores CDE necesarios para calcular el presupuesto.");
  }
  const container = $("cad-preflight-results");
  const section = document.createElement("section");
  const heading = document.createElement("h3");
  heading.textContent = selection.countryCode
    ? `Metrados y plantilla SAP de Obra · ${selection.countryCode === "CO" ? "Colombia" : "Perú"}`
    : "Metrados IFC · Excel";
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  status.textContent = "Enviando el IFC al motor para generar el Excel…";
  section.append(heading, status);
  container.hidden = false;
  container.append(section);

  const run = await api.createTakeoffRun(
    conversion.model_version_id,
    conversion.cde_document_id,
    selection.rulesetVersion,
    `dxf-cs05:${crypto.randomUUID()}`,
  );
  activeTakeoff = { modelVersionId: conversion.model_version_id, runId: run.run_id };
  status.textContent = `Takeoff ${run.run_id} · ${run.status}. Consultando el resultado…`;

  while (true) {
    const result = await api.takeoffRun(run.run_id);
    if (result.status === "failed") {
      status.textContent = `Falló el cálculo ${run.run_id}: ${result.error_code ?? "error sin código"}.`;
      toast(status.textContent, "bad");
      return;
    }
    if (result.status === "completed" || result.status === "completed_with_warnings") {
      const budget = result.summary?.budget;
      const pricedLines = isObject(budget) && typeof budget.priced_lines === "number"
        ? budget.priced_lines
        : null;
      const unpricedLines = isObject(budget) && typeof budget.unpriced_lines === "number"
        ? budget.unpriced_lines
        : null;
      status.textContent = pricedLines === null
        ? `Takeoff ${run.run_id} · ${result.costing_status ?? "metrados IFC listos"}.`
        : `Takeoff ${run.run_id} · ${result.costing_status} · ${pricedLines} partidas con precio${unpricedLines === null ? "" : ` · ${unpricedLines} sin precio`}. Propuesta no contractual.`;
      appendTakeoffDownloadButtons(section, run.run_id);
      try {
        await downloadTakeoffArtifact(run.run_id, "xlsx");
        status.textContent += " Excel generado y descargado.";
      } catch (error) {
        status.textContent += " No se pudo descargar automáticamente; usa el botón Excel.";
        fail(error);
      }
      return;
    }
    status.textContent = `Takeoff ${run.run_id} · ${result.status} · esperando el motor de costeo…`;
    await new Promise<void>((resolve) => window.setTimeout(resolve, 3000));
  }
}

async function startImportedConversionTakeoff(
  imported: IfcImportResult,
  filename: string,
  selection: TakeoffSelection,
) {
  const run = await api.createTakeoffRun(
    imported.model_version_id,
    imported.cde_document_id,
    selection.rulesetVersion,
    `ifc-cs05:${crypto.randomUUID()}`,
  );
  activeTakeoff = { modelVersionId: imported.model_version_id, runId: run.run_id };
  setMsg(`IFC importado al gemelo. Takeoff ${run.run_id} · ${run.status}; preparando el Excel…`);

  while (true) {
    const result = await api.takeoffRun(run.run_id);
    if (result.status === "failed") {
      const message = `Fallaron los metrados de ${filename} (${run.run_id}): ${result.error_code ?? "error sin codigo"}.`;
      setMsg(message);
      toast(message, "bad");
      return;
    }
    if (result.status === "completed" || result.status === "completed_with_warnings") {
      const budget = result.summary?.budget;
      const pricedLines = isObject(budget) && typeof budget.priced_lines === "number"
        ? budget.priced_lines
        : null;
      const unpricedLines = isObject(budget) && typeof budget.unpriced_lines === "number"
        ? budget.unpriced_lines
        : null;
      const message = pricedLines === null
        ? `IFC importado. Takeoff ${run.run_id} · ${result.costing_status ?? "metrados IFC listos"}.`
        : `IFC importado. Takeoff ${run.run_id} · ${result.costing_status} · ${pricedLines} partidas con precio${unpricedLines === null ? "" : ` · ${unpricedLines} sin precio`}.`;
      setMsg(message);
      const section = document.createElement("section");
      appendTakeoffDownloadButtons(section, run.run_id);
      $("cad-preflight-results").hidden = false;
      $("cad-preflight-results").append(section);
      try {
        await downloadTakeoffArtifact(run.run_id, "xlsx");
        setMsg(`${message} Excel generado y descargado.`);
      } catch (error) {
        setMsg(`${message} No se pudo descargar automáticamente; usa el botón Excel.`);
        fail(error);
      }
      toast(message, "ok", 7000);
      return;
    }
    await new Promise<void>((resolve) => window.setTimeout(resolve, 3000));
  }
}

async function processSelectedCad(force = false) {
  const file = selectedCadFile;
  if (!file || !connected() || cadProcessingInProgress || (!force && autoCadProcessingAttemptedFor !== file)) return;
  const availability = cadAvailability(file);
  if (!availability.enabled) {
    $("convert-dwg-status").textContent = availability.message;
    setMsg(availability.message);
    updateCadConversionButton();
    return;
  }
  cadProcessingInProgress = true;
  updateCadConversionButton();
  const isDwg = /\.dwg$/i.test(file.name);
  $("convert-dwg-status").textContent = isDwg
    ? "Convirtiendo DWG a DXF y generando IFC4 3D…"
    : "Generando IFC4 3D desde el DXF…";
  setMsg(isDwg ? "Enviando el DWG al conversor privado…" : "Enviando el DXF al generador IFC4…");
  try {
    selectedDxfUnitOverride = readDxfUnitOverride();
    selectedDxfRoofConfiguration = readDxfRoofConfiguration();
    const takeoffSelection = selectedTakeoffRuleset(file.name);
    let dxf: Blob;
    let filename: string;
    let warningCount = 0;
    if (isDwg) {
      filename = file.name.replace(/\.dwg$/i, "") + ".dxf";
      if (convertedDxfForFile?.source === file) {
        ({ blob: dxf, warningCount } = convertedDxfForFile);
      } else {
        const response = await api.convertDwg(file);
        warningCount = Number(response.headers.get("X-Conversion-Warnings") ?? "0");
        dxf = await response.blob();
        convertedDxfForFile = { source: file, blob: dxf, warningCount };
        const url = URL.createObjectURL(dxf);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = filename;
        anchor.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
      }
    } else {
      dxf = file;
      filename = file.name;
    }

    if (selectedCadFile !== file) return;
    if (dxf.size > 100 * 1024 * 1024) {
      throw new Error("El DXF supera el límite de conversión de 100 MiB.");
    }
    setMsg("Preanalizando unidades, geometría, capas y evidencia del DXF…");
    const preflight = await api.preflightDxf(dxf, filename);
    if (selectedCadFile !== file) return;
    renderDxfPreflight(preflight);
    let conversionUnitOverride: DxfUnitOverride;
    let unitSelectionMode: DxfUnitSelectionMode;
    let automaticUnitDecision = "";
    if (selectedDxfUnitOverride === "auto") {
      unitSelectionMode = "automatic";
      if (preflight.unit_analysis.recommended_unit) {
        conversionUnitOverride = preflight.unit_analysis.recommended_unit;
        automaticUnitDecision = ` · unidad ${conversionUnitOverride} seleccionada automáticamente por las cotas`;
      } else if (
        preflight.unit_analysis.status !== "NEEDS_REVIEW"
        && preflight.unit_analysis.header_factor_to_meters !== null
      ) {
        conversionUnitOverride = "header";
        automaticUnitDecision = " · se conservaron las unidades declaradas en el DXF, sin contradicción detectada";
      } else {
        const message = "Conversión detenida: la evidencia no permite elegir una unidad con seguridad. Revisa las cotas y selecciona metros o milímetros antes de reintentar.";
        $("convert-dwg-status").textContent = message;
        setMsg(message);
        toast(message, "bad", 7000);
        return;
      }
    } else {
      conversionUnitOverride = selectedDxfUnitOverride;
      unitSelectionMode = conversionUnitOverride === "header" ? "declared" : "manual";
    }
    if (preflight.unit_analysis.status === "NEEDS_REVIEW" && conversionUnitOverride === "header") {
      const message = "Conversión detenida: las cotas contradicen la unidad declarada. Selecciona metros o milímetros y vuelve a procesar.";
      $("convert-dwg-status").textContent = message;
      setMsg(message);
      toast(message, "bad", 7000);
      return;
    }

    setMsg("Analizando la evidencia previa con los agentes locales…");
    const analysis: SignedCadAgentAnalysis = await api.analyzeDxf(dxf, filename);
    if (analysis.agents.length === 0) {
      throw new Error("La conversión se detuvo porque ningún agente CAD devolvió un informe.");
    }
    if (selectedCadFile !== file) return;
    renderCadAgentResults(analysis);
    if (selectedCadFile !== file) return;

    setMsg("Creando IFC4 3D desde el DXF y registrando el modelo…");
    const conversion = await api.convertDxfToIfc(
      dxf,
      filename,
      true,
      conversionUnitOverride,
      selectedDxfRoofConfiguration,
      unitSelectionMode,
    );
    const attachedAnalysis = await api.attachCadAgentAnalysis(conversion.conversion_id, analysis)
      // El IFC ya está registrado: un fallo al anexar el informe no debe impedir el takeoff.
      .catch((error) => {
        fail(error);
        return null;
      });
    if (attachedAnalysis) conversion.report = attachedAnalysis.report;
    renderDxfConversionSummary(conversion.report);
    void startConversionTakeoff(conversion, takeoffSelection).catch(fail);
    const ifcBytes = await api.modelFile(conversion.model_version_id);
    await showModel(ifcBytes, conversion.filename);
    await refreshModels(true);
    const unitMessage = conversion.report.unit_override === "m"
      ? ` · escala aplicada: 1 unidad = 1 m${automaticUnitDecision}`
      : conversion.report.unit_override === "mm"
        ? ` · escala aplicada: 1 unidad = 1 mm${automaticUnitDecision}`
        : automaticUnitDecision;
    const slabCount = conversion.report.inferred_interfloor_slabs?.generated ?? 0;
    const roofGenerated = conversion.report.inferred_roof?.generated ?? false;
    const roofArea = conversion.report.inferred_roof?.footprint_area_m2;
    const roofAreaMessage = roofGenerated && roofArea != null
      ? ` (${roofArea.toFixed(2)} m² preliminares)`
      : "";
    const slabMessage = selectedDxfRoofConfiguration === "residential-slabs-015" || selectedDxfRoofConfiguration === "residential-slabs-015-pitched"
      ? ` · ${slabCount} losas entre pisos y azotea ${roofGenerated ? `generada${roofAreaMessage}` : "no generada"} · espesores, refuerzo y material pendientes de revisión profesional`
      : "";
    const excludedCount = Number(conversion.report.classification_summary?.excluded_entity_count ?? 0);
    const annotationCount = conversion.report.excluded_annotation_entity_count;
    const annotationMessage = annotationCount === undefined
      ? ""
      : ` · ${annotationCount} anotaciones 2D omitidas del modelo`;
    const costingMessage = takeoffSelection.countryCode
      ? ` - plantilla SAP de Obra y metrados ${takeoffSelection.countryCode} disponibles`
      : " · Excel de metrados IFC solicitado";
    const ifcMessage = `IFC4 Pro en estado ${conversion.report.quality} | ${conversion.report.converted_entity_count} elementos 3D | ${conversion.report.space_count ?? 0} espacios | ${excludedCount} entidades excluidas con trazabilidad${annotationMessage}${unitMessage}${slabMessage}${costingMessage} | datos referenciales: validar por proyecto.`;
    const status = $("convert-dwg-status");
    const statusText = document.createTextNode(ifcMessage);
    status.replaceChildren(statusText);
    if (conversion.viewer_url) {
      const viewerLink = document.createElement("a");
      viewerLink.href = conversion.viewer_url;
      viewerLink.target = "_blank";
      viewerLink.rel = "noopener";
      viewerLink.className = "btn small";
      viewerLink.textContent = "Abrir visor BIM Pro avanzado";
      viewerLink.addEventListener("click", (event) => {
        event.preventDefault();
        const popup = window.open("about:blank", "_blank");
        void api.bimProViewer(conversion.conversion_id).then((blob) => {
          const url = URL.createObjectURL(blob);
          if (popup) {
            popup.location.href = url;
            window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
          } else {
            const anchor = document.createElement("a");
            anchor.href = url;
            anchor.target = "_blank";
            anchor.rel = "noopener";
            anchor.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
          }
        }).catch((error) => {
          popup?.close();
          fail(error);
        });
      });
      status.append(" ", viewerLink);
    }
    setMsg(ifcMessage);
    toast(ifcMessage, "info", 7000);
    const result = `${ifcMessage} ${attachedAnalysis ? "Análisis CAD incorporado" : "Análisis CAD NO incorporado"} al reporte de conversión · ${analysis.agents.length} roles` +
      ` · ${warningCount} advertencia(s) DWG→DXF.`;
    statusText.textContent = result;
    setMsg(result);
    toast(result, "info", 7000);
  } catch (error) {
    $("convert-dwg-status").textContent = "El procesamiento CAD no se completó. Puedes reintentar.";
    fail(error);
  } finally {
    cadProcessingInProgress = false;
    updateCadConversionButton();
    if (selectedCadFile && selectedCadFile !== file && connected()) void autoProcessSelectedCad();
  }
}

function addDemoEvent(message: string) {
  const item = document.createElement("div");
  item.className = "demo-event";
  const time = document.createElement("time");
  time.textContent = new Date().toLocaleTimeString("es-CO", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const text = document.createElement("span");
  text.textContent = message;
  item.append(time, text);
  $("demo-events").prepend(item);
  while ($("demo-events").childElementCount > 6) $("demo-events").lastElementChild?.remove();
}
const demoEventMessages = [
  "Persona DEMO recorriendo el sendero central",
  "Automóvil DEMO en circulación por la vía perimetral",
  "Ronda virtual: parque y pileta ornamental",
  "Camioneta DEMO en acceso al conjunto",
  "Canal virtual CAM 02 · parque · simulación activa",
  "Ascensor DEMO · recorrido de cabina animado",
];
let demoEventIndex = 0;
const demoActivityTimer = window.setInterval(() => {
  if ($<HTMLSelectElement>("mv").value === "community" && !document.hidden) {
    addDemoEvent(demoEventMessages[demoEventIndex++ % demoEventMessages.length]);
  }
}, 5000);
void demoActivityTimer;

async function refreshModels(selectNewest = false) {
  const mvs = await api.modelVersions(); const sel = $<HTMLSelectElement>("mv"); const prev = sel.value; const withFile = mvs.filter((m) => m.has_file);
  sel.innerHTML = '<option value="">Selecciona un modelo…</option><option value="community">Conjunto residencial completo · DEMO</option><option value="demo">IFC de ejemplo · torre_demo.ifc</option>' + withFile.map((m) => `<option value="${m.id}">${esc(m.model_key)} v${esc(m.version)} · ${m.entity_count} ent.</option>`).join("");
  if (selectNewest && withFile[0]) sel.value = withFile[0].id; else if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
  if (selectNewest || (sel.value && (!modelLoaded || sel.value !== prev))) await loadSelected();     // no recarga el mismo modelo ya mostrado (evita parpadeo y trabajo inútil)
}
async function loadSelected() {
  const v = $<HTMLSelectElement>("mv").value;
  if (!v) { showImportStart(); return; }
  if (v === "community") { showCommunityDemo(); return; }
  try { if (v === "demo") await showModel(new Uint8Array(await (await fetch(`${import.meta.env.BASE_URL}torre_demo.ifc`)).arrayBuffer()), "IFC de ejemplo"); else { await showModel(await api.modelFile(v), "modelo del gemelo"); shownModelVersion = v; } } catch (e) { loading(false); fail(e); }
}

function renderMepLayers(network: MepNetwork) {
  const summary = summarizeMepLayers(network), names: Record<MepLayer, string> = { water: "Agua", gas: "Gas", electrical: "Eléctrico", hvac: "HVAC", fire: "Incendio" };
  const color = (value: number) => `#${value.toString(16).padStart(6, "0")}`;
  const layers = $("mep-layers"); layers.hidden = false;
  layers.innerHTML = `<div class="mep-heading"><strong>Redes MEP</strong><span>${summary.systems} sistema(s) IFC</span></div>` +
    `<div class="mep-layer-list">${MEP_DISCIPLINES.map((layer) => {
      const count = summary.counts[layer], active = viewer.isMepLayerVisible(layer);
        const systemCount = summary.systemCounts[layer];
        const systems = network.systems.filter((system) => system.discipline === layer);
        const conceptual = systems.some((system) => system.conceptual);
        const available = count > 0, pressed = available && active;
        const status = count > 0
          ? `${count} componente(s) · ${systemCount} sistema(s)`
          : conceptual
            ? `${systemCount} propuesta(s) · sin rutas`
            : systemCount > 0
              ? `${systemCount} sistema(s) · sin componentes`
              : "Sin modelo IFC";
        return `<button type="button" class="mep-toggle${pressed ? " active" : ""}" data-mep-layer="${layer}" aria-pressed="${pressed}" title="${names[layer]} · ${status}" ${available ? "" : "disabled"}><i style="--mep-color:${color(MEP_LAYER_COLORS[layer])}"></i>${names[layer]}<small>${status}</small></button>`;
    }).join("")}</div>` +
    `<div class="mep-summary">${summary.conceptualSystems
      ? `${summary.conceptualSystems} propuesta(s) conceptual(es), sin geometría ni conexiones; no habilitan control.`
      : summary.systems
        ? `${summary.connections} conexión(es) IFC verificadas`
        : "El IFC no contiene sistemas MEP agrupados"}${summary.unclassified ? ` · ${summary.unclassified} equipo(s) sin sistema` : ""}</div>`;
}

function renderStructuralReadiness(report: StructuralReadinessReport) {
  const container = $("structural-review-result");
  container.replaceChildren();

  const summary = document.createElement("div");
  summary.className = "wf-summary warn";
  summary.textContent = `${report.filename} · ${report.schema} · ${report.coverage.structural_element_count} elemento(s) estructural(es) candidato(s). Estado: revisión profesional pendiente.`;
  container.append(summary);

  const inventory = document.createElement("ul");
  inventory.className = "structural-inventory";
  const labels: Record<string, string> = {
    beams_and_members: "Vigas y miembros",
    columns: "Columnas",
    slabs: "Losas",
    foundations: "Cimentaciones",
    walls: "Muros",
    loadbearing_walls: "Muros declarados portantes",
    reinforcement: "Elementos de armadura",
    grids: "Ejes",
    storeys: "Niveles",
  };
  for (const [key, label] of Object.entries(labels)) {
    const item = document.createElement("li");
    item.textContent = `${label}: ${report.inventory[key] ?? 0}`;
    inventory.append(item);
  }
  container.append(inventory);

  const coverage = document.createElement("p");
  coverage.className = "muted";
  coverage.textContent = `Cantidades IFC: ${report.coverage.elements_with_quantities}/${report.coverage.structural_element_count} · Materiales: ${report.coverage.elements_with_materials}/${report.coverage.structural_element_count}`;
  container.append(coverage);

  if (report.report_version === "structural-readiness-v2") {
    const identities = document.createElement("p");
    identities.className = "muted";
    identities.textContent =
      `Identidad IFC: ${report.coverage.elements_with_global_ids ?? 0}/${report.coverage.structural_element_count} con GlobalId · ` +
      `Posicionamiento: ${report.coverage.elements_with_placements ?? 0}/${report.coverage.structural_element_count} con ObjectPlacement`;
    container.append(identities);

    if (report.units) {
      const unitText = Object.entries(report.units).map(([name, unit]) =>
        `${name}: ${unit.status === "DECLARED" ? unit.label : "no declarada"}`
      ).join(" · ");
      const units = document.createElement("p");
      units.className = "muted";
      units.textContent = `Unidades del proyecto: ${unitText}`;
      container.append(units);
    }

    if (report.analysis_contract) {
      const contract = document.createElement("p");
      contract.className = "muted";
      contract.textContent =
        `Este estado (${report.analysis_contract.status}) aplica solo al análisis/diseño estructural. ` +
        "No bloquea el metrado ni el presupuesto preliminar. " +
        `Entradas estructurales pendientes: ${report.analysis_contract.required_inputs.join(", ")}. ` +
        "No se infieren datos de ingeniería ni se presenta un cálculo.";
      container.append(contract);
    }
  }

  const checks = document.createElement("div");
  checks.className = "structural-checks";
  for (const check of report.checks) {
    const card = document.createElement("article");
    card.className = `structural-check ${check.severity === "warning" ? "warn" : "info"}`;
    const title = document.createElement("strong");
    title.textContent = check.title;
    const evidence = document.createElement("p");
    evidence.textContent = check.evidence;
    const action = document.createElement("p");
    action.textContent = `Siguiente paso: ${check.recommended_action}`;
    card.append(title, evidence, action);
    checks.append(card);
  }
  container.append(checks);

  const disclaimer = document.createElement("p");
  disclaimer.className = "muted";
  disclaimer.textContent = report.disclaimer;
  container.append(disclaimer);
}

function renderStructuralDesignDraft(draft: StructuralDesignDraft) {
  const container = $("structural-design-result");
  container.replaceChildren();

  const card = document.createElement("article");
  card.className = "structural-design-v2-result";
  const status = document.createElement("strong");
  status.textContent = `Estado ${draft.status} · ${draft.report.implemented_preliminary_checks_pass ? "sin incumplimientos detectados en las comprobaciones preliminares implementadas" : "hay comprobaciones preliminares que requieren revisión"}`;
  card.append(status);

  const quantities = document.createElement("p");
  quantities.textContent =
    `${draft.report.beams.length} viga(s) · ${draft.report.columns.length} columna(s) · ` +
    `${draft.report.footings.length} zapata(s) · ${draft.report.mep_conflicts.length} conflicto(s) MEP reportado(s).`;
  card.append(quantities);

  const integrity = document.createElement("p");
  integrity.textContent = `Diseño ${draft.design_id} · proyecto ${draft.project_id} · revisión ${draft.revision} · SHA-256 ${draft.artifact_sha256}`;
  card.append(integrity);

  const validation = document.createElement("p");
  validation.textContent =
    `Revisión profesional pendiente. Referencia del entregable: ${draft.professional_validation.deliverable_id} · ` +
    `versión ${draft.professional_validation.deliverable_version}. El hash no es una firma digital.`;
  card.append(validation);

  const warnings = document.createElement("ul");
  warnings.className = "structural-design-v2-warnings";
  const warningMessages = draft.report.warnings.length
    ? draft.report.warnings
    : ["Sin advertencias adicionales del motor; esto no equivale a aprobación."];
  for (const message of warningMessages) {
    const item = document.createElement("li");
    item.textContent = message;
    warnings.append(item);
  }
  card.append(warnings);
  container.append(card);
}

function renderStructuralDesignDrafts(drafts: StructuralDesignSummary[]) {
  const container = $("structural-design-result");
  container.replaceChildren();
  if (!drafts.length) {
    container.textContent = "No hay borradores guardados para este tenant.";
    return;
  }
  for (const draft of drafts) {
    const card = document.createElement("article");
    card.className = "structural-design-v2-draft";
    const title = document.createElement("strong");
    title.textContent = `${draft.status} · ${draft.revision} · ${draft.created_at}`;
    const details = document.createElement("p");
    details.textContent = `Diseño ${draft.id} · proyecto ${draft.project_id} · SHA-256 ${draft.artifact_sha256}`;
    card.append(title, details);
    for (const format of ["dxf", "memo"] as const) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn small";
      button.textContent = format === "dxf" ? "Descargar DXF" : "Descargar memoria";
      button.addEventListener("click", () => { void downloadStructuralArtifact(draft.id, format); });
      card.append(button);
    }
    container.append(card);
  }
}

async function downloadStructuralArtifact(designId: string, format: "dxf" | "memo") {
  try {
    const blob = await api.structuralDesignArtifact(designId, format);
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `structural-${designId}${format === "dxf" ? ".dxf" : "-memo.txt"}`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
    $("structural-design-status").textContent = `${format === "dxf" ? "DXF" : "Memoria"} descargado como borrador; no autoriza construcción.`;
  } catch (error) {
    $("structural-design-status").textContent = `No se pudo descargar el artefacto: ${error instanceof Error ? error.message : String(error)}`;
    fail(error);
  }
}

// ================= modelo =================
/** Versión del gemelo cuya geometría está en pantalla; null si es DEMO o un archivo local. */
let shownModelVersion: string | null = null;
async function showModel(data: Uint8Array, label: string) {
  shownModelVersion = null;
  if ($<HTMLSelectElement>("mv").value === "community") $<HTMLSelectElement>("mv").value = "demo";
  $("demo-status").hidden = true;
  $("demo-view-wrap").hidden = true;
  $("spatial-title").textContent = "Espacial";
  $<HTMLInputElement>("tree-search").placeholder = "Buscar por nombre, clase o GlobalId";
  setDemoLegend(false);
  loading(true, `Procesando ${label}…`); const a = await ensureIfc(); if (modelID >= 0) { try { a.CloseModel(modelID); } catch { /* ya cerrado */ } }
  clearSelection(); const r = await openIfc(a, data); $("import-start").hidden = true; $("facade-color-controls").hidden = false; modelID = r.modelID; viewer.load(r); renderMepLayers(r.mep);
  if (!modelLoaded) { viewer.setXray(true); press("xray", true); }
  $<HTMLInputElement>("tree-search").value = "";
  tree = await buildSpatialTree(a, modelID); treeView.setTree(tree); $("tree-count").textContent = `${countElements(tree)} elem.`;
  const [lo, hi] = viewer.heightRange(); void lo; void hi; setMsg(`${label}: ${r.meshes.length} elementos · ${r.schema}`); loading(false); modelLoaded = true;
  await colorize(); rebuildGraph();
  if (connected()) await kpis();
  else {
    $("kpis").innerHTML = `<div class="k"><b>${r.meshes.length}</b><span>Elementos en el IFC local · sin datos IoT</span></div>`;
    $("n-sensors").textContent = "—"; $("n-alerts").textContent = "—"; $("n-critical").textContent = "—";
    $("label-sensors").textContent = "Sin telemetría";
    $("label-alerts").textContent = "Sin datos";
    $("label-critical").textContent = "Sin datos";
  }
  if (E2E) (window as any).__bimReady?.();
}
const descendants = (n: TreeNode): number[] => [n.expressID, ...n.children.flatMap(descendants)];

// ================= salud del gemelo sobre el modelo =================
/** Estado visual = el PEOR entre la severidad de la anomalía abierta y el índice de salud (salud < 40 es crítica aunque la anomalía sea «media»). */
export const sevToHealth = (score: number | null, anoms: number, worst: string | null): Health | null => {
  const rank: Record<Health, number> = { ok: 0, warn: 1, bad: 2 }; let out: Health | null = null; const up = (h: Health) => { if (out == null || rank[h] > rank[out]) out = h; };
  if (anoms > 0) up(sevClass(worst) === "bad" ? "bad" : "warn"); if (score != null) up(score >= 70 ? "ok" : score >= 40 ? "warn" : "bad"); return out;
};
const HEX: Record<Health, number> = { bad: 0xe5484d, warn: 0xf0b429, ok: 0x2fbf71 };
async function colorize() {
  if (!connected()) return; let hm; try { hm = await api.healthMap(); } catch (e) { return fail(e); }
  viewer.clearTints(); health.clear(); const hmap = new Map<string, Health>();
  for (const e of hm) { const sev = sevToHealth(e.health_score, e.open_anomalies, e.worst_severity); health.set(e.global_id, { node_id: e.node_id, name: e.name, score: e.health_score, sev, anoms: e.open_anomalies, worst: e.worst_severity }); if (sev) { viewer.tint(e.global_id, HEX[sev]); hmap.set(e.global_id, sev); } }
  treeView.setHealth(hmap);
}
async function loadAnoms() {
  if ($<HTMLSelectElement>("mv").value === "community") { renderDemoNotices(); return; }
  try { const a = await api.anomalies(60); $("anoms").innerHTML = a.length ? a.map((x: any) => `<div class="row"><span>${esc(x.node_name || x.node_code)} · ${esc(x.metric)}</span><span class="sev-${sevClass(x.severity)}">${esc(x.severity)}</span></div>`).join("") : '<div class="muted">Sin anomalías abiertas ✔</div>'; } catch (e) { fail(e); }
}

// ================= selección =================
function setInteriorUi(active: boolean) {
  $("interior-controls").hidden = !active;
  const button = $<HTMLButtonElement>("toolbar").querySelector<HTMLButtonElement>('[data-act="interior"]')!;
  button.setAttribute("aria-pressed", String(active));
  button.textContent = active ? "Salir de vista interior" : "Vista interior";
  if (active) {
    button.disabled = false;
    $("interior-step").textContent = `Esquina ${viewer.interiorCornerIndex + 1} / ${viewer.interiorCornerCount}`;
  } else updateInteriorAvailability(viewer.selected[0]?.userData.ifcType ?? null, viewer.selected);
}
function updateInteriorAvailability(ifcType: string | null, meshes: THREE.Mesh[] = []) {
  const button = $<HTMLButtonElement>("toolbar").querySelector<HTMLButtonElement>('[data-act="interior"]')!;
  const canOpen = ifcType?.toUpperCase() === "IFCSPACE" && viewer.interiorViewCount(meshes) >= 2;
  button.disabled = !viewer.interiorActive && !canOpen;
  button.title = viewer.interiorActive
    ? "Salir de la vista interior"
    : canOpen
      ? "Explorar el IfcSpace seleccionado desde sus esquinas"
      : "Selecciona un IfcSpace con geometría 3D de altura navegable";
}
function clearSelection() {
  seq += 1;
  if (viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); }
  selExpress = null; selNodeId = null; viewer.setSelection([]); $("sel-label").hidden = true; treeView.setActive(null);
  document.getElementById("material-panel")?.remove();
  updateInteriorAvailability(null);
}
async function selectMeshes(ms: THREE.Mesh[], info: { name: string; ifcType: string; globalId: string | null; expressID: number | null }, fit = false) {
  if (viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); }
  viewer.setSelection(ms); selExpress = info.expressID; if (info.expressID != null) treeView.setActive(info.expressID); if (fit) viewer.fit(ms);
  updateInteriorAvailability(info.ifcType, ms);
  points = [];
  const h = info.globalId ? health.get(info.globalId) : undefined; const lab = $("sel-label");
  const visualProxy = ms.some((mesh) => mesh.userData.visualProxy);
  const renderLabel = () => { lab.innerHTML = selectionLabelHtml(info.name || info.ifcType, h ? { score: h.score, sev: h.sev, anoms: h.anoms } : undefined, points, visualProxy); lab.className = `sel-label ${h?.sev === "bad" ? "bad" : h?.sev === "warn" ? "warn" : ""}`; };
  renderLabel(); lab.hidden = !ms.length; placeLabel();
  const token = ++seq; let psets: Pset[] = []; try { if (ifcApi && modelID >= 0 && info.expressID != null) psets = await readPsets(ifcApi, modelID, info.expressID); } catch { /* sin psets */ }
  if (token !== seq) return; renderInspector({ ...info, psets }, null); activateTab("tab-inspector");
  if (!connected() || !info.globalId) return;
  try {
    const n = await api.lookup(info.globalId); if (token !== seq) return; selNodeId = n.node_id; const detail = await api.nodeDetail(n.node_id); if (token !== seq) return;
    points = (detail.points ?? []).map((p: any) => ({ id: p.id, name: p.name, value: p.value, canonical_unit: p.canonical_unit, quality: p.quality })); renderLabel(); renderInspector({ ...info, psets }, detail);
    if (String(n.node_type).startsWith("ifc")) await offerLink(info.globalId); else { await loadTimeline(n.node_id); rebuildGraph(); }
  } catch (e) { if (!(e instanceof ApiError && e.status === 404)) fail(e); else { selNodeId = null; $("detail").insertAdjacentHTML("beforeend", `<div class="muted" style="margin-top:12px">Este elemento no tiene nodo en el gemelo (importa el IFC con «materializar nodos»).</div>`); } }
}
function renderInspector(info: { name: string; ifcType: string; globalId: string | null; psets: Pset[] }, detail: any | null) {
  $("detail").innerHTML = inspectorHtml({ name: info.name, ifcType: info.ifcType, globalId: info.globalId, detail, psets: info.psets });
  void renderMaterialPanel(info);
  $("detail").querySelectorAll<HTMLElement>("[data-copy]").forEach((b) => b.addEventListener("click", () => { void navigator.clipboard?.writeText(b.dataset.copy!); toast("GlobalId copiado", "ok", 1800); }));
  const cards = $("detail").querySelectorAll<HTMLElement>("[data-p]"); cards.forEach((c) => { const go = () => { cards.forEach((x) => x.classList.remove("sel")); c.classList.add("sel"); void spark(c.dataset.p!); }; c.addEventListener("click", go); c.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); }); });
  const first = cards[0]; if (first) void spark(first.dataset.p!);
}

async function fileAsBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return btoa(binary);
}

async function renderMaterialPanel(info: { globalId: string | null }) {
  const modelId = $<HTMLSelectElement>("mv").value;
  if (!connected() || !info.globalId || !modelId || modelId === "demo" || modelId === "community") return;
  const renderSeq = seq;
  const panel = document.createElement("section");
  panel.id = "material-panel";
  panel.className = "material-panel";
  panel.setAttribute("aria-live", "polite");
  panel.innerHTML = `<h3 class="sec">Material y presupuesto</h3>
    <p class="material-note">Selecciona un material con precio de fuente fechado o marca No aplica. Los índices son referencias, no precios unitarios.</p>
    <label>País del material<select id="material-country"><option value="CO">Colombia · COP</option><option value="PE">Perú · PEN</option></select></label>
    <label>Buscar material<input id="material-search" type="search" maxlength="120" placeholder="Código, nombre o categoría"></label>
    <label>Catálogo<select id="material-choice"><option value="">Cargando opciones…</option></select></label>
    <div id="material-price" class="material-note"></div>
    <label class="material-noapply"><input id="material-noapply" type="checkbox"> No aplica a este elemento</label>
    <button id="material-save" class="btn primary wide" type="button" disabled>Guardar selección</button>
    <p id="material-status" class="material-note" role="status"></p>
    <details class="material-details"><summary>Agregar una opción al catálogo</summary>
      <form id="material-create-form" class="material-form">
        <label>Código<input name="code" maxlength="100" required></label>
        <label>Nombre<input name="name" maxlength="300" required></label>
        <label>Categoría<input name="category" maxlength="120" required></label>
        <label>Unidad<input name="unit" maxlength="40" placeholder="m3, kg, unidad…" required></label>
        <button class="btn" type="submit">Crear material</button>
      </form>
    </details>
    <details class="material-details"><summary>Importar cotizaciones CSV/XLSX</summary>
      <p class="material-note">Carga de hasta 10 MiB/5000 filas; se valida antes de confirmar. El mismo archivo no se importa dos veces.</p>
      <input id="material-price-file" type="file" accept=".csv,.xlsx">
      <button id="material-price-preview" class="btn" type="button">Validar cotizaciones</button>
      <button id="material-price-commit" class="btn primary" type="button" hidden>Confirmar importación</button>
      <p id="material-price-import-status" class="material-note" role="status"></p>
    </details>
    <details class="material-details"><summary>Importar índice público CSV/XLSX</summary>
      <p class="material-note">Los índices se almacenan aparte y nunca se convierten en cotizaciones de materiales.</p>
      <input id="material-index-file" type="file" accept=".csv,.xlsx">
      <button id="material-index-preview" class="btn" type="button">Validar índice</button>
      <button id="material-index-commit" class="btn primary" type="button" hidden>Confirmar importación</button>
      <p id="material-index-import-status" class="material-note" role="status"></p>
      <div id="material-index-values" class="material-index-values"></div>
    </details>
    <details class="material-details"><summary>Impuestos (reglas configuradas)</summary>
      <label>Empresa (opcional)<input id="material-company" maxlength="36" placeholder="UUID de empresa"></label>
      <button id="material-tax-calc" class="btn" type="button" disabled>Calcular impuesto</button>
      <p id="material-tax-status" class="material-note" role="status"></p>
    </details>`;
  $("detail").append(panel);

  const country = panel.querySelector<HTMLSelectElement>("#material-country")!;
  const search = panel.querySelector<HTMLInputElement>("#material-search")!;
  const choice = panel.querySelector<HTMLSelectElement>("#material-choice")!;
  const noApply = panel.querySelector<HTMLInputElement>("#material-noapply")!;
  const save = panel.querySelector<HTMLButtonElement>("#material-save")!;
  const status = panel.querySelector<HTMLElement>("#material-status")!;
  const priceDetail = panel.querySelector<HTMLElement>("#material-price")!;
  const selectedFile = (selector: string) => panel.querySelector<HTMLInputElement>(selector)?.files?.[0] ?? null;
  let selectedMaterials: ConstructionMaterial[] = [];
  let savedSelection: MaterialSelection | undefined;
  let activeObservation: ConstructionMaterial | undefined;
  let pendingPriceFile: File | null = null;
  let pendingIndexFile: File | null = null;

  try {
    const storedCountry = localStorage.getItem("bim.material-country");
    if (storedCountry === "CO" || storedCountry === "PE") country.value = storedCountry;
  } catch { /* el selector conserva el país predeterminado */ }

  const loadCatalog = async (initial = false) => {
    const requestSeq = renderSeq;
    const [materials, selections] = await Promise.all([
      api.constructionMaterials(country.value as "CO" | "PE", search.value),
      initial ? api.materialSelections(modelId) : Promise.resolve([]),
    ]);
    if (requestSeq !== seq || !panel.isConnected) return;
    selectedMaterials = materials;
    if (initial) savedSelection = selections.find((item) => item.element_global_id === info.globalId);
    choice.replaceChildren(new Option("Selecciona un material", ""));
    for (const material of materials) {
      const option = new Option(`${material.category} · ${material.name} · ${material.unit}`, material.id);
      choice.add(option);
    }
    if (initial && savedSelection?.material_id) choice.value = savedSelection.material_id;
    noApply.checked = initial && Boolean(savedSelection?.not_applicable);
    choice.disabled = noApply.checked;
    save.disabled = !choice.value && !noApply.checked;
    if (materials.length === 0) {
      status.textContent = "No hay materiales activos para este país/búsqueda. Agrega un material o registra cotizaciones para un material existente.";
    } else {
      status.textContent = savedSelection
        ? savedSelection.not_applicable ? "Selección actual: No aplica." : `Selección guardada: ${savedSelection.code ?? ""} ${savedSelection.name ?? ""}`.trim()
        : "Este elemento aún no tiene selección guardada.";
    }
    renderSelectedPrice();
  };

  const renderSelectedPrice = () => {
    activeObservation = selectedMaterials.find((item) => item.id === choice.value);
    if (!activeObservation) {
      priceDetail.textContent = "";
      panel.querySelector<HTMLButtonElement>("#material-tax-calc")!.disabled = true;
      return;
    }
    const material = activeObservation;
    const amount = material.unit_price
      ? `${material.currency} ${material.unit_price}/${material.unit}`
      : "Sin observación de precio";
    const validity = material.price_status === "EXPIRED" ? " · observación vencida"
      : material.price_status === "VALIDITY_UNKNOWN" ? " · vigencia no informada"
        : material.price_status === "WITHIN_VALIDITY" ? " · dentro de su vigencia declarada"
          : "";
    priceDetail.textContent = `${amount}${material.source_name ? ` · ${material.source_name}` : ""}${material.observed_on ? ` · observado ${material.observed_on}` : ""}${validity}`;
    panel.querySelector<HTMLButtonElement>("#material-tax-calc")!.disabled = !material.price_observation_id;
  };

  const upload = async (kind: "price" | "index", dryRun: boolean) => {
    const file = kind === "price" ? pendingPriceFile : pendingIndexFile;
    const output = panel.querySelector<HTMLElement>(kind === "price" ? "#material-price-import-status" : "#material-index-import-status")!;
    if (!file) { output.textContent = "Selecciona un archivo CSV o XLSX."; return; }
    try {
      const content = await fileAsBase64(file);
      const result = kind === "price"
        ? await api.importMaterialPrices(file.name, content, dryRun)
        : await api.importCostIndices(file.name, content, dryRun);
      const errors = Array.isArray(result.errors) ? result.errors.map((item: any) => `fila ${item.row}: ${item.errors.join(", ")}`).join(" | ") : "";
      output.textContent = dryRun
        ? `${result.rows_valid}/${result.rows_total} filas válidas${errors ? ` · ${errors}` : ""}`
        : `${result.rows_imported} filas importadas.`;
      panel.querySelector<HTMLButtonElement>(kind === "price" ? "#material-price-commit" : "#material-index-commit")!.hidden =
        !dryRun || !result.can_import;
      if (!dryRun && kind === "price") await loadCatalog();
      if (!dryRun && kind === "index") {
        const indexRows = await api.costIndices(country.value as "CO" | "PE");
        panel.querySelector<HTMLElement>("#material-index-values")!.textContent = indexRows.slice(0, 5)
          .map((row) => `${row.series_name} · ${row.region_code ?? "sin región"} · ${row.reference_period}: ${row.index_value}`)
          .join(" | ");
      }
    } catch (error) { fail(error); }
  };

  country.addEventListener("change", () => {
    try { localStorage.setItem("bim.material-country", country.value); } catch { /* persisted server data is unaffected */ }
    void loadCatalog().catch(fail);
  });
  search.addEventListener("input", () => { void loadCatalog().catch(fail); });
  choice.addEventListener("change", () => {
    save.disabled = !choice.value && !noApply.checked;
    renderSelectedPrice();
  });
  noApply.addEventListener("change", () => {
    choice.disabled = noApply.checked;
    save.disabled = !choice.value && !noApply.checked;
    renderSelectedPrice();
  });
  save.addEventListener("click", async () => {
    try {
      const result = noApply.checked
        ? await api.setMaterialSelection(modelId, info.globalId!, { not_applicable: true })
        : await api.setMaterialSelection(modelId, info.globalId!, { material_id: choice.value });
      savedSelection = result;
      status.textContent = noApply.checked ? "Guardado: No aplica." : "Selección guardada en el modelo IFC.";
      toast("Selección de material guardada", "ok");
    } catch (error) { fail(error); }
  });
  panel.querySelector<HTMLFormElement>("#material-create-form")!.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = new FormData(form);
    try {
      await api.createConstructionMaterial({
        country_code: country.value as "CO" | "PE",
        code: String(values.get("code") ?? "").trim(),
        name: String(values.get("name") ?? "").trim(),
        category: String(values.get("category") ?? "").trim(),
        unit: String(values.get("unit") ?? "").trim(),
      });
      form.reset();
      toast("Material agregado al catálogo", "ok");
      await loadCatalog();
    } catch (error) { fail(error); }
  });
  panel.querySelector<HTMLInputElement>("#material-price-file")!.addEventListener("change", (event) => {
    pendingPriceFile = (event.target as HTMLInputElement).files?.[0] ?? null;
    panel.querySelector<HTMLButtonElement>("#material-price-commit")!.hidden = true;
  });
  panel.querySelector<HTMLInputElement>("#material-index-file")!.addEventListener("change", (event) => {
    pendingIndexFile = (event.target as HTMLInputElement).files?.[0] ?? null;
    panel.querySelector<HTMLButtonElement>("#material-index-commit")!.hidden = true;
  });
  panel.querySelector<HTMLButtonElement>("#material-price-preview")!.addEventListener("click", () => { void upload("price", true); });
  panel.querySelector<HTMLButtonElement>("#material-price-commit")!.addEventListener("click", () => { void upload("price", false); });
  panel.querySelector<HTMLButtonElement>("#material-index-preview")!.addEventListener("click", () => { void upload("index", true); });
  panel.querySelector<HTMLButtonElement>("#material-index-commit")!.addEventListener("click", () => { void upload("index", false); });
  panel.querySelector<HTMLButtonElement>("#material-tax-calc")!.addEventListener("click", async () => {
    if (!activeObservation?.price_observation_id) return;
    const taxStatus = panel.querySelector<HTMLElement>("#material-tax-status")!;
    const companyId = panel.querySelector<HTMLInputElement>("#material-company")!.value.trim();
    try {
      const result = await api.estimateMaterialTax(activeObservation.id, activeObservation.price_observation_id, companyId);
      taxStatus.textContent = result.status === "TAX_CALCULATED_FROM_CONFIGURED_RULE"
        ? `Base ${result.base_amount} · impuesto ${result.tax_amount} · total ${result.total_amount} ${result.currency}`
        : result.status === "TAX_INCLUDED_IN_SOURCE_PRICE"
          ? `La fuente indica impuesto incluido. Total registrado: ${result.total_amount} ${result.currency}; no se vuelve a calcular.`
          : "Tratamiento de impuesto desconocido; se requiere validar la cotización.";
    } catch (error) { fail(error); }
  });
  await loadCatalog(true);
}

async function spark(pointId: string) {
  const minutes = Number(($("detail").querySelector("#spark-range") as HTMLSelectElement | null)?.value ?? 240); const c = $("detail").querySelector<HTMLCanvasElement>("#spark"); if (!c) return;
  try { const s = await api.series(pointId, minutes); const p = points.find((x) => x.id === pointId); const t = $("detail").querySelector("#spark-title"); if (t) t.textContent = `Historial · ${p?.name ?? ""}`; drawSeries(c, s.map((q: any) => q.value), p?.canonical_unit ?? ""); } catch (e) { fail(e); }
}
$("detail").addEventListener("change", (e) => { if ((e.target as HTMLElement).id === "spark-range") { const s = $("detail").querySelector<HTMLElement>(".sensor-card.sel"); if (s) void spark(s.dataset.p!); } });
async function selectTreeNode(n: TreeNode) {
  const ids = n.children.length ? descendants(n) : [n.expressID]; const ms = viewer.meshesOf(ids);
  await selectMeshes(ms, { name: n.name, ifcType: n.type, globalId: n.globalId, expressID: n.expressID }, true);
  if (n.children.length) { $("detail").insertAdjacentHTML("afterbegin", `<div class="chips" style="margin-bottom:10px"><span class="chip">${ms.length} elementos con geometría</span></div>`); }
}
async function pick(p: PickInfo) { await selectMeshes(viewer.byExpress.get(p.expressID) ?? [p.mesh], { name: p.name, ifcType: p.ifcType, globalId: p.globalId, expressID: p.expressID }); }
async function selectByGlobalId(gid: string, fit = true) { const ms = viewer.byGlobal.get(gid); if (!ms?.length) return false; const u = ms[0].userData; await selectMeshes(ms, { name: u.name, ifcType: u.ifcType, globalId: gid, expressID: u.expressID }, fit); return true; }

// ================= enlace geometría <-> equipo operativo =================
async function offerLink(globalId: string) {
  let nodes: any[] = []; try { nodes = (twinGraph ?? (twinGraph = await api.graph())).nodes.filter((n) => !String(n.node_type).startsWith("ifc") && !["site", "building", "floor", "storey", "space", "zone"].includes(n.node_type)); } catch (e) { return fail(e); }
  const box = $("linkbox"); box.innerHTML = `<div class="linkbox"><h3>${icon("link", 14)} Enlazar con equipo</h3><div class="muted">Este elemento aún no está enlazado a un equipo del gemelo: al enlazarlo mostrará salud, telemetría y anomalías.</div>
    <select id="lnk" aria-label="Equipo operativo">${nodes.length ? nodes.map((n) => `<option value="${n.id}">${esc(n.name)} · ${esc(n.node_type)} (${esc(n.code)})</option>`).join("") : "<option value=''>No hay equipos operativos</option>"}</select>
    <button id="lnkgo" class="btn primary wide" ${nodes.length ? "" : "disabled"}>Enlazar</button></div>`;
  $("lnkgo").onclick = async () => { const nid = $<HTMLSelectElement>("lnk").value; if (!nid) return;
    try { await api.linkElement(globalId, nid); toast("Elemento enlazado: ahora muestra datos del equipo", "ok"); await colorize(); await selectByGlobalId(globalId, false); } catch (e) { fail(e); } };
}

// ================= puntero: clic, tooltip y etiqueta =================
const cv = $<HTMLCanvasElement>("cv"); let down = [0, 0]; let hoverRaf = 0;
cv.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
cv.addEventListener("pointerup", (e) => { if (viewer.interiorActive || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return; const p = viewer.pickAt(e.clientX, e.clientY); if (p) void pick(p); else { clearSelection(); } });
cv.addEventListener("pointermove", (e) => {
  if (hoverRaf) return; hoverRaf = requestAnimationFrame(() => { hoverRaf = 0; if (e.buttons) { $("tooltip3d").classList.add("hidden"); return; }
    if (viewer.interiorActive) { $("tooltip3d").classList.add("hidden"); return; }
    const p = viewer.pickAt(e.clientX, e.clientY), tt = $("tooltip3d"); if (!p) { tt.classList.add("hidden"); cv.style.cursor = "default"; return; } cv.style.cursor = "pointer";
    const h = p.globalId ? health.get(p.globalId) : undefined, b = $("view").getBoundingClientRect(); tt.classList.remove("hidden"); tt.style.left = `${e.clientX - b.left}px`; tt.style.top = `${e.clientY - b.top}px`;
    $("tt-title").textContent = p.name || p.ifcType; $("tt-status").textContent = p.ifcType.replace(/^IFC/i, "");
    $("tt-body").innerHTML = h ? `<div class="${h.sev === "bad" ? "bad" : h.sev === "ok" ? "ok" : ""}">${icon("heart", 12)} Salud ${h.score == null ? "—" : Math.round(h.score)}/100${h.anoms ? ` · ${h.anoms} anomalía(s)` : ""}</div><div>${esc(h.name)}</div>` : p.mesh.userData.demo ? "Elemento representado para demostración · sin activo físico" : connected() ? "Sin gemelo enlazado" : "Inicia sesión para ver el gemelo";
  });
});
cv.addEventListener("pointerleave", () => $("tooltip3d").classList.add("hidden"));
function placeLabel() { const lab = $("sel-label"); const p = viewer.project(viewer.selected); if (!p) { lab.hidden = true; return; } lab.hidden = false; lab.style.left = `${p.x}px`; lab.style.top = `${p.y}px`; }
(function labelLoop() { if (viewer.selected.length) placeLabel(); requestAnimationFrame(labelLoop); })();
$<HTMLElement>("mep-layers").addEventListener("click", (event) => {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-mep-layer]"); if (!button || button.disabled) return;
  const layer = button.dataset.mepLayer as MepLayer, visible = !viewer.isMepLayerVisible(layer);
  viewer.setMepLayerVisible(layer, visible); button.setAttribute("aria-pressed", String(visible)); button.classList.toggle("active", visible);
});

// ================= barra de herramientas del visor =================
const press = (act: string, on: boolean) => $("toolbar").querySelector(`[data-act="${act}"]`)?.setAttribute("aria-pressed", String(on));
function act(a: string) {
  if (a === "home") { if (viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); } viewer.home(); return; }
  if (a === "interior") {
    if (viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); updateInteriorAvailability("IFCSPACE", viewer.selected); return; }
    const count = viewer.enterInteriorView(viewer.selected);
    if (!count) { toast("Este espacio no tiene geometría IFC 3D suficiente para crear cámaras interiores.", "info", 3500); return; }
    setInteriorUi(true); updateInteriorAvailability("IFCSPACE", viewer.selected); return;
  }
  if (a === "wire") { viewer.setWireframe(!viewer.wire); press("wire", viewer.wire); } if (a === "xray") { viewer.setXray(!viewer.xray); press("xray", viewer.xray); }
  if (a === "isolate") { if (!viewer.selected.length && !viewer.isolate) { toast("Selecciona un elemento para aislarlo", "info", 2500); return; } viewer.setIsolate(!viewer.isolate); press("isolate", viewer.isolate); }
  if (a === "section") { const on = viewer.section == null; $("section-wrap").hidden = !on; viewer.setSection(on ? Number($<HTMLInputElement>("section").value) / 100 : null); press("section", on); }
}
$("toolbar").addEventListener("click", (e) => { const b = (e.target as HTMLElement).closest<HTMLElement>("[data-act]"); if (b) act(b.dataset.act!); });
$<HTMLButtonElement>("interior-prev").addEventListener("click", () => {
  if (!viewer.interiorActive) return;
  viewer.setInteriorCorner(viewer.interiorCornerIndex - 1);
  $("interior-step").textContent = `Esquina ${viewer.interiorCornerIndex + 1} / ${viewer.interiorCornerCount}`;
});
$<HTMLButtonElement>("interior-next").addEventListener("click", () => {
  if (!viewer.interiorActive) return;
  viewer.setInteriorCorner(viewer.interiorCornerIndex + 1);
  $("interior-step").textContent = `Esquina ${viewer.interiorCornerIndex + 1} / ${viewer.interiorCornerCount}`;
});
$<HTMLInputElement>("facade-color").addEventListener("input", (event) => {
  const value = (event.currentTarget as HTMLInputElement).value;
  viewer.setFacadeColor(Number.parseInt(value.slice(1), 16));
});
$<HTMLButtonElement>("facade-color-reset").addEventListener("click", () => {
  $<HTMLInputElement>("facade-color").value = "#ffffff";
  viewer.setFacadeColor(0xffffff);
});
$("section").addEventListener("input", () => { const v = Number($<HTMLInputElement>("section").value); $("section-val").textContent = `${v}%`; viewer.setSection(v / 100); });
document.addEventListener("keydown", (e) => {
  const t = e.target as HTMLElement; if (["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName) || e.ctrlKey || e.metaKey) return;
  const k = e.key.toLowerCase();
  if (k === "escape" && viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); updateInteriorAvailability("IFCSPACE", viewer.selected); return; }
  if (k === "h") act("home"); else if (k === "w") act("wire"); else if (k === "x") act("xray"); else if (k === "i") act("isolate"); else if (k === "f") { if (viewer.interiorActive) { viewer.exitInteriorView(); setInteriorUi(false); } viewer.fit(viewer.selected); } else if (k === "escape") { clearSelection(); if (viewer.isolate) act("isolate"); }
});

// ================= pestañas =================
function activateTab(id: string) {
  document.querySelectorAll<HTMLElement>(".tab-btn").forEach((b) => { const on = b.dataset.target === id; b.classList.toggle("active", on); b.setAttribute("aria-selected", String(on)); });
  document.querySelectorAll<HTMLElement>(".tab-content").forEach((c) => c.classList.toggle("active", c.id === id));
  if (id === "tab-graph") { rebuildGraph(); graph.start(); } else graph.stop(); if (id === "tab-workflow") void loadTimeline(selNodeId);
}
document.querySelectorAll<HTMLElement>(".tab-btn").forEach((b) => b.addEventListener("click", () => activateTab(b.dataset.target!)));
$<HTMLButtonElement>("structural-review-run").addEventListener("click", async () => {
  const modelVersionId = $<HTMLSelectElement>("mv").value;
  const result = $("structural-review-result");
  if (!connected()) {
    setMsg("Inicia sesión para auditar un IFC guardado en el gemelo.");
    return;
  }
  if (!modelVersionId || modelVersionId === "community" || modelVersionId === "demo") {
    setMsg("Selecciona un modelo IFC importado al gemelo antes de ejecutar la auditoría estructural.");
    return;
  }
  const button = $<HTMLButtonElement>("structural-review-run");
  button.disabled = true;
  result.textContent = "Analizando la presencia de elementos y metadatos estructurales del IFC…";
  try {
    renderStructuralReadiness(await api.structuralReadiness(modelVersionId));
  } catch (error) {
    result.textContent = `No se pudo completar la auditoría: ${error instanceof Error ? error.message : String(error)}`;
    fail(error);
  } finally {
    button.disabled = false;
  }
});
$<HTMLButtonElement>("structural-design-new-project-id").addEventListener("click", () => {
  if (!globalThis.crypto?.randomUUID) {
    $("structural-design-status").textContent = "Este navegador no puede generar un UUID seguro. Pega el UUID de un proyecto existente.";
    return;
  }
  $<HTMLInputElement>("structural-design-project-id").value = crypto.randomUUID();
});
$<HTMLButtonElement>("structural-design-generate").addEventListener("click", async () => {
  const status = $("structural-design-status");
  if (!connected()) {
    status.textContent = "Inicia sesión con un tenant para crear un borrador persistente.";
    setMsg("Inicia sesión antes de generar el borrador estructural.");
    return;
  }

  const projectId = $<HTMLInputElement>("structural-design-project-id");
  const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  if (!projectId.reportValidity() || !uuidPattern.test(projectId.value.trim())) {
    status.textContent = "Ingresa un UUID válido de proyecto o genera uno nuevo.";
    projectId.focus();
    return;
  }
  const fieldIds = [
    "structural-design-nx", "structural-design-ny", "structural-design-dx",
    "structural-design-dy", "structural-design-floors", "structural-design-dead",
    "structural-design-live", "structural-design-roof-live", "structural-design-fc",
    "structural-design-fy", "structural-design-soil", "structural-design-axial",
  ];
  const fields = fieldIds.map((id) => $<HTMLInputElement>(id));
  if (!fields.every((field) => field.reportValidity())) {
    status.textContent = "Corrige los campos marcados antes de generar.";
    return;
  }
  const value = (id: string) => $<HTMLInputElement>(id).valueAsNumber;
  const nx = value("structural-design-nx");
  const ny = value("structural-design-ny");
  const axialLoad = value("structural-design-axial");
  const columns = [];
  for (let ix = 0; ix < nx; ix += 1) {
    for (let iy = 0; iy < ny; iy += 1) {
      columns.push({
        id: ix < 10 && iy < 10 ? `C${ix}${iy}` : `C${ix}-${iy}`,
        height_m: 3,
        section: "0.40x0.40" as const,
        axial_load_kn: axialLoad,
      });
    }
  }
  const request: StructuralDesignRequest = {
    project_id: projectId.value.trim(),
    revision: "R0",
    code: "ACI318-19 + ASCE7-22 (preliminar)",
    material: {
      concrete_fc_mpa: value("structural-design-fc"),
      steel_fy_mpa: value("structural-design-fy"),
      soil_bearing_kpa: value("structural-design-soil"),
    },
    loads: {
      dead_load_kpa: value("structural-design-dead"),
      live_load_kpa: value("structural-design-live"),
      roof_live_load_kpa: value("structural-design-roof-live"),
    },
    grid: {
      nx,
      ny,
      dx_m: value("structural-design-dx"),
      dy_m: value("structural-design-dy"),
      floors: value("structural-design-floors"),
    },
    columns,
  };
  const generate = $<HTMLButtonElement>("structural-design-generate");
  activeStructuralDesign = null;
  $<HTMLButtonElement>("structural-design-download-dxf").disabled = true;
  $<HTMLButtonElement>("structural-design-download-memo").disabled = true;
  $<HTMLButtonElement>("structural-design-copy-validation").disabled = true;
  generate.disabled = true;
  status.textContent = "Generando DXF y memoria, y guardando el borrador en el tenant…";
  try {
    const draft = await api.structuralDesignDraft(request);
    if (draft.status !== "DRAFT" || draft.construction_authorized !== false || draft.professional_validation_required !== true) {
      throw new Error("La API no confirmó el estado seguro de borrador y revisión profesional.");
    }
    activeStructuralDesign = draft;
    renderStructuralDesignDraft(draft);
    $<HTMLButtonElement>("structural-design-download-dxf").disabled = false;
    $<HTMLButtonElement>("structural-design-download-memo").disabled = false;
    $<HTMLButtonElement>("structural-design-copy-validation").disabled = false;
    status.textContent = `Borrador ${draft.design_id} guardado. La revisión profesional sigue pendiente; no autoriza construcción.`;
  } catch (error) {
    $("structural-design-result").replaceChildren();
    status.textContent = `No se pudo generar o guardar el borrador: ${error instanceof Error ? error.message : String(error)}`;
    fail(error);
  } finally {
    generate.disabled = false;
  }
});
$<HTMLButtonElement>("structural-design-list").addEventListener("click", async () => {
  const status = $("structural-design-status");
  if (!connected()) {
    status.textContent = "Inicia sesión con un tenant para consultar sus borradores guardados.";
    return;
  }
  const button = $<HTMLButtonElement>("structural-design-list");
  button.disabled = true;
  status.textContent = "Consultando borradores guardados del tenant…";
  try {
    const drafts = await api.structuralDesignDrafts();
    renderStructuralDesignDrafts(drafts);
    status.textContent = `${drafts.length} borrador(es) guardado(s) para este tenant.`;
  } catch (error) {
    status.textContent = `No se pudieron consultar los borradores: ${error instanceof Error ? error.message : String(error)}`;
    fail(error);
  } finally {
    button.disabled = false;
  }
});
$<HTMLButtonElement>("structural-design-download-dxf").addEventListener("click", () => {
  if (activeStructuralDesign) void downloadStructuralArtifact(activeStructuralDesign.design_id, "dxf");
});
$<HTMLButtonElement>("structural-design-download-memo").addEventListener("click", () => {
  if (activeStructuralDesign) void downloadStructuralArtifact(activeStructuralDesign.design_id, "memo");
});
$<HTMLButtonElement>("structural-design-copy-validation").addEventListener("click", async () => {
  const draft = activeStructuralDesign;
  if (!draft) return;
  try {
    if (!navigator.clipboard?.writeText) throw new Error("El portapapeles no está disponible en este contexto del navegador.");
    await navigator.clipboard.writeText(JSON.stringify(draft.professional_validation, null, 2));
    $("structural-design-status").textContent = "Referencia copiada. Compártela con el profesional que verificará los archivos; no contiene una firma ni una aprobación.";
  } catch (error) {
    $("structural-design-status").textContent = `No se pudo copiar la referencia: ${error instanceof Error ? error.message : String(error)}`;
    fail(error);
  }
});
$("demo-view").addEventListener("change", (event) => {
  const zone = (event.target as HTMLSelectElement).value;
  viewer.focusDemo(zone);
});
$("ifc-tree").addEventListener("click", (event) => {
  if ($<HTMLSelectElement>("mv").value !== "community") return;
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-demo-category]");
  if (!button) return;
  const zone = button.dataset.demoZone!;
  const category = button.dataset.demoCategory!;
  $<HTMLSelectElement>("demo-view").value = zone;
  viewer.focusDemo(zone);
  const meshes: THREE.Mesh[] = [];
  viewer.group?.traverse((object) => {
    if (object instanceof THREE.Mesh && String(object.userData.demoLabel ?? "").includes(category)) meshes.push(object);
  });
  if (meshes.length) void selectMeshes(meshes, { name: button.innerText.replace(/\s+DEMO$/, ""), ifcType: category, globalId: null, expressID: meshes[0].userData.expressID ?? null }, true);
});
document.querySelectorAll<HTMLButtonElement>("[data-demo-camera]").forEach((button) => button.addEventListener("click", () => {
  const zone = button.dataset.demoCamera!;
  $<HTMLSelectElement>("demo-view").value = zone;
  viewer.focusDemo(zone);
}));

// ================= grafo de conocimiento =================
const graph = new GraphView($<HTMLCanvasElement>("knowledge-canvas"), $("g-tip"), (n) => void onGraphSelect(n));
async function loadGraph() { if (!connected()) return; try { twinGraph = await api.graph(); } catch (e) { fail(e); } }
/** Sin sesión, el grafo se construye con la estructura espacial del propio IFC (sigue siendo real). */
function treeToGraph(t: TreeNode): TwinGraph {
  const nodes: TwinGraph["nodes"] = [], edges: TwinGraph["edges"] = []; const spatial: Record<string, string> = { IFCSITE: "site", IFCBUILDING: "building", IFCBUILDINGSTOREY: "storey", IFCSPACE: "space" };
  const walk = (n: TreeNode, parent: TreeNode | null) => { if (n.type === "IFCPROJECT") { n.children.forEach((c) => walk(c, null)); return; } nodes.push({ id: String(n.expressID), node_type: spatial[n.type] ?? "equipment", code: n.type, name: n.name });
    if (parent) edges.push({ from_node: String(parent.expressID), to_node: String(n.expressID), relation: "CONTAINS" }); n.children.forEach((c) => walk(c, n)); };
  walk(t, null); return { nodes, edges };
}
function rebuildGraph() {
  let g: TwinGraph | null = connected() ? twinGraph : null; if (!g && tree) g = treeToGraph(tree); if (!g) return;
  const m = buildGraphModel(g, { showIfc: showIfcNodes, focusId: connected() ? selNodeId : null, points, steps }); graph.setModel(m.nodes, m.edges);
}
async function onGraphSelect(n: GNode) {
  if (n.id.startsWith("sst:")) { activateTab("tab-workflow"); return; } if (n.id.startsWith("an:")) { activateTab("tab-workflow"); return; } if (n.id.startsWith("pt:")) { activateTab("tab-inspector"); return; }
  if (!connected()) { const ms = viewer.meshesOf([Number(n.id)]); if (ms.length) await selectMeshes(ms, { name: n.label, ifcType: n.ref ?? "", globalId: ms[0].userData.globalId, expressID: Number(n.id) }, true); return; }
  try { const d = await api.nodeDetail(n.twinId ?? n.id); const gid = d.ifc?.global_id; if (gid && (await selectByGlobalId(gid))) return; selNodeId = n.twinId ?? n.id; points = (d.points ?? []).map((p: any) => ({ id: p.id, name: p.name, value: p.value, canonical_unit: p.canonical_unit, quality: p.quality })); renderInspector({ name: d.node.name, ifcType: d.node.node_type, globalId: null, psets: [] }, d); activateTab("tab-inspector"); } catch (e) { fail(e); }
}
$<HTMLInputElement>("g-ifc").addEventListener("change", (e) => { showIfcNodes = (e.target as HTMLInputElement).checked; rebuildGraph(); });
$("g-reheat").addEventListener("click", () => graph.reheat());

// ================= flujo operativo y actividad en vivo =================
async function loadTimeline(nodeId: string | null) {
  const sum = $("wf-summary"), box = $("wf-timeline");
  if (!connected()) { sum.className = "wf-summary"; sum.innerHTML = "<b>Sin sesión</b>Conéctate para ver el flujo operativo del equipo."; box.innerHTML = ""; return; }
  if (!nodeId) { sum.className = "wf-summary"; sum.innerHTML = "<b>Selecciona un equipo</b>Haz clic en un equipo del visor, del árbol o del grafo para ver su flujo operativo."; box.innerHTML = ""; return; }
  try { const t = await api.timeline(nodeId); steps = t.steps; const v = toView(steps), s = summarize(v);
    sum.className = `wf-summary ${s.blocked ? "bad" : s.awaitingHuman ? "warn" : ""}`; sum.innerHTML = `<b>${esc(s.headline)}</b>${v.length} etapa(s) registradas para este equipo`;
    box.innerHTML = v.length ? v.map((x) => `<div class="wf-step ${x.state}"><div class="wf-icon">${icon(x.state === "completed" ? "check" : x.icon, 11)}</div><div class="wf-content"><h4>${esc(x.title)}</h4><p>${esc(x.detail)}</p><span class="when">${esc(x.when)}</span></div></div>`).join("") : '<div class="muted">Este equipo no tiene actividad registrada.</div>'; } catch (e) { fail(e); }
}
const liveItem = (e: LiveEvent, fresh = false) => { const h = humanize(e); return `<div class="item tone-${h.tone}${fresh ? " new" : ""}"><span class="d"></span><div>${esc(h.text)}<small>#${e.sequence} · ${esc(e.topic)}</small></div></div>`; };
async function startLive(attempt: number, authVersion: number) {
  const isCurrent = () => authAttempts.isCurrent(attempt) && api.authVersion === authVersion && connected();
  poller?.stop();
  const activePoller = new LivePoller((t, a, l) => api.replay(t, a, l), async (ev) => {
    const box = $("live"); box.insertAdjacentHTML("afterbegin", ev.map((e) => liveItem(e, true)).reverse().join("")); ev.forEach((e) => { const h = humanize(e); if (h.tone === "bad" || h.tone === "warn") toast(h.text, h.tone === "bad" ? "bad" : "warn"); });
    if (ev.some((e) => e.topic === "twin.anomaly.detected")) { $("pill-critical").classList.add("flash"); setTimeout(() => $("pill-critical").classList.remove("flash"), 2600); }
    await Promise.all([kpis(), colorize(), loadAnoms(), selNodeId ? loadTimeline(selNodeId) : Promise.resolve()]);
  });
  poller = activePoller;
  try {
    const hist = await activePoller.prime(8);
    if (!isCurrent() || poller !== activePoller) return;
    $("live").innerHTML = hist.length ? hist.reverse().map((e) => liveItem(e)).join("") : '<div class="muted">Sin eventos recientes. Se mostrarán aquí en cuanto ocurran.</div>';
    activePoller.start(5000, fail);
  } catch (e) {
    if (isCurrent()) fail(e);
  }
}

// ================= conexión, carga de archivos y refresco =================
async function downloadSelectedConstructionReport(format: "details" | "xlsx") {
  if (!connected()) {
    const message = "Inicia sesión en «Conexión» para generar el informe con los datos del gemelo.";
    setMsg(message);
    $("conn-panel").hidden = false;
    $("conn-toggle").setAttribute("aria-expanded", "true");
    toast(message, "info");
    return;
  }
  const modelVersionId = $<HTMLSelectElement>("mv").value;
  if (!modelVersionId || modelVersionId === "community" || modelVersionId === "demo") {
    const message = "Selecciona un modelo IFC importado al gemelo; los escenarios DEMO no generan informes de proyecto.";
    setMsg(message);
    toast(message, "warn");
    return;
  }

  const button = $<HTMLButtonElement>(format === "details" ? "report-html" : "report-xlsx");
  button.disabled = true;
  try {
    const takeoffRunId = activeTakeoff?.modelVersionId === modelVersionId
      ? activeTakeoff.runId
      : null;
    let blob: Blob;
    if (takeoffRunId) {
      const run = await api.takeoffRun(takeoffRunId);
      if (run.status !== "completed" && run.status !== "completed_with_warnings") {
        const message = `El takeoff ${takeoffRunId} sigue en estado ${run.status}; el informe estará disponible al completarse.`;
        setMsg(message);
        toast(message, "info");
        return;
      }
      blob = await api.downloadTakeoffReport(takeoffRunId, format === "details" ? "html" : "xlsx");
    } else {
      blob = await api.downloadConstructionReport(format, modelVersionId);
    }
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = takeoffRunId
      ? `takeoff-${takeoffRunId}.${format === "details" ? "html" : "xlsx"}`
      : format === "details"
        ? `detalle-construccion-${new Date().toISOString().replace(/[:.]/g, "-")}.html`
        : `SAP-Obra-${new Date().toISOString().replace(/[:.]/g, "-")}.xlsx`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
    const message = format === "details" ? "Informe detallado descargado." : "Plantilla SAP de Obra descargada.";
    setMsg(message);
    toast(message, "ok");
  } catch (error) {
    fail(error);
  } finally {
    button.disabled = false;
  }
}

async function downloadSelectedBimViewer() {
  if (!connected()) {
    const message = "Inicia sesión para descargar el visor HTML del proyecto.";
    setMsg(message);
    $("conn-panel").hidden = false;
    $("conn-toggle").setAttribute("aria-expanded", "true");
    toast(message, "info");
    return;
  }
  const modelVersionId = $<HTMLSelectElement>("mv").value;
  if (!modelVersionId || modelVersionId === "community" || modelVersionId === "demo") {
    const message = "Selecciona un modelo IFC importado; los escenarios DEMO no tienen un visor guardado.";
    setMsg(message);
    toast(message, "warn");
    return;
  }

  const button = $<HTMLButtonElement>("viewer-html");
  button.disabled = true;
  try {
    let blob: Blob;
    try {
      blob = await api.bimProViewerForModel(modelVersionId);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) throw error;
      // Sin visor BIM Pro guardado (modelo cargado como IFC): se genera desde la geometría del modelo.
      if (shownModelVersion !== modelVersionId) {
        await showModel(await api.modelFile(modelVersionId), "modelo del gemelo");
        shownModelVersion = modelVersionId;
      }
      const title = $<HTMLSelectElement>("mv").selectedOptions[0]?.textContent?.trim() || "Modelo BIM";
      blob = new Blob([buildViewerHtml(viewer.exportMeshes(), title)], { type: "text/html" });
    }
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `visor-bim-${modelVersionId}.html`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
    const message = "Visor HTML descargado.";
    setMsg(message);
    toast(message, "ok");
  } catch (error) {
    fail(error);
  } finally {
    button.disabled = false;
  }
}

$("conn-toggle").addEventListener("click", () => { const p = $<HTMLElement>("conn-panel"); p.hidden = !p.hidden; $("conn-toggle").setAttribute("aria-expanded", String(!p.hidden)); });
$("login").addEventListener("click", async () => {
  if (loginPending) return;
  loginPending = true;
  const attempt = authAttempts.begin();
  poller?.stop();
  poller = null;
  api.token = "";
  sessionValidated = false;
  clearAuthSession(undefined, true);
  saveAuthSession({
    token: "",
    tenantId: $<HTMLInputElement>("tenant").value.trim(),
    email: $<HTMLInputElement>("email").value.trim(),
  });
  $<HTMLInputElement>("tok").value = "";
  setSessionUi();
  const loginButton = $<HTMLButtonElement>("login");
  loginButton.disabled = true;
  api.base = $<HTMLInputElement>("api").value.trim();
  sessionStorage.setItem("bim.api", api.base);
  try {
    const token = await api.login($<HTMLInputElement>("tenant").value.trim(), $<HTMLInputElement>("email").value.trim(), $<HTMLInputElement>("pwd").value);
    if (!authAttempts.isCurrent(attempt)) return;
    $<HTMLInputElement>("tok").value = token;
    $<HTMLInputElement>("pwd").value = "";
    api.token = token;
    await connect(token, attempt);
  } catch (e) {
    if (authAttempts.isCurrent(attempt)) fail(e);
  } finally {
    loginPending = false;
    loginButton.disabled = false;
  }
});
$("conn").addEventListener("click", () => { if (!loginPending) void connect($<HTMLInputElement>("tok").value.trim()); });
function renderDesignFloorElevations() {
  const container = $("design-level-elevations");
  const floorCount = Number($<HTMLInputElement>("design-floors").value);
  const previousValues = new Map(
    Array.from(container.querySelectorAll<HTMLInputElement>("input[data-level]"))
      .map((input) => [Number(input.dataset.level), input.value] as const),
  );
  container.replaceChildren();
  if (!Number.isInteger(floorCount) || floorCount < 1 || floorCount > 20) return;
  for (let level = 1; level <= floorCount; level += 1) {
    const label = document.createElement("label");
    label.textContent = `Nivel ${String(level).padStart(2, "0")} · elevación (m)`;
    const input = document.createElement("input");
    input.type = "number";
    input.step = "0.01";
    input.required = true;
    input.dataset.level = String(level);
    input.setAttribute("aria-label", `Elevación del nivel ${level} en metros`);
    input.value = previousValues.get(level) ?? "";
    label.append(input);
    container.append(label);
  }
}
$<HTMLInputElement>("design-floors").addEventListener("input", renderDesignFloorElevations);
renderDesignFloorElevations();
$<HTMLButtonElement>("generate-design").addEventListener("click", async () => {
  if (!connected()) {
    const message = "Inicia sesión para generar y guardar el borrador en la plataforma.";
    $("generate-design-status").textContent = message;
    toast(message, "info");
    return;
  }
  const projectType = $<HTMLSelectElement>("design-type").value as Parameters<Api["generateDesignDraft"]>[0]["project_type"];
  const mode = $<HTMLSelectElement>("design-mode").value;
  if (![
    "casa", "edificio", "conjunto_residencial", "conjunto_casas",
    "conjunto_edificios", "empresa", "fabrica", "almacen", "nave",
    "hotel", "centro_comercial", "local_comercial",
  ].includes(projectType)) return;
  if (mode !== "modular" && mode !== "reticular" && mode !== "hybrid") return;
  const floors = Number($<HTMLInputElement>("design-floors").value);
  const elevationInputs = Array.from(
    $("design-level-elevations").querySelectorAll<HTMLInputElement>("input[data-level]"),
  );
  const floorElevations = elevationInputs.map((input) =>
    input.value.trim() === "" ? Number.NaN : Number(input.value),
  );
  const width = Number($<HTMLInputElement>("design-width").value);
  const depth = Number($<HTMLInputElement>("design-depth").value);
  const bedrooms = Number($<HTMLInputElement>("design-bedrooms").value);
  const bathrooms = Number($<HTMLInputElement>("design-bathrooms").value);
  const quantity = Number($<HTMLInputElement>("design-quantity").value);
  if (!Number.isInteger(floors) || floors < 1 || floors > 20
    || !Number.isFinite(width) || !Number.isFinite(depth) || !Number.isFinite(quantity)) {
    $("generate-design-status").textContent = "Completa pisos y medidas con valores numéricos.";
    return;
  }
  if (floorElevations.length !== floors || floorElevations.some((elevation) => !Number.isFinite(elevation))) {
    $("generate-design-status").textContent = "Ingresa la elevación en metros de cada nivel antes de generar.";
    return;
  }
  if (floorElevations.some((elevation, index) => index > 0 && elevation <= floorElevations[index - 1])) {
    $("generate-design-status").textContent = "Las elevaciones deben aumentar estrictamente desde el nivel 1.";
    return;
  }
  $("generate-design-status").textContent = "Generando plano DXF 2D desde datos generales…";
  try {
    const blob = await api.generateDesignDraft({
      project_type: projectType,
      mode,
      floors,
      floor_elevations_m: floorElevations,
      width_m: width,
      depth_m: depth,
      bedrooms,
      bathrooms,
      quantity,
      patio: $<HTMLInputElement>("design-patio").checked,
      stairs: $<HTMLInputElement>("design-stairs").checked,
    });
    const url = URL.createObjectURL(blob);
    const filename = `borrador_${projectType}_${mode}_${floors}pisos.dxf`;
    generatedDesignDxf = new File([blob], filename, { type: "application/dxf" });
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    const projectNames: Record<typeof projectType, string> = {
      casa: "Casa",
      edificio: "Edificio",
      conjunto_residencial: "Conjunto residencial",
      conjunto_casas: "Conjunto de casas",
      conjunto_edificios: "Conjunto de edificios",
      empresa: "Empresa / oficina",
      fabrica: "Fábrica / planta industrial",
      almacen: "Almacén / depósito",
      nave: "Nave industrial",
      hotel: "Hotel / hospedaje",
      centro_comercial: "Centro comercial",
      local_comercial: "Local comercial",
    };
    const modeNames = { modular: "Modular por ambientes", reticular: "Reticular estructural", hybrid: "Híbrido" };
    const details: [string, string][] = [
      ["Tipo de proyecto", projectNames[projectType]],
      ["Sistema de distribución", modeNames[mode]],
      ["Pisos", String(floors)],
      ["Elevaciones por nivel", floorElevations.map((elevation, index) => `N${String(index + 1).padStart(2, "0")}: ${elevation.toFixed(2)} m`).join(" · ")],
      ["Dimensiones", `${width} m × ${depth} m`],
      ["Habitaciones", String(bedrooms)],
      ["Baños", String(bathrooms)],
      ["Bloques / unidades", String(quantity)],
      ["Patio", $<HTMLInputElement>("design-patio").checked ? "Sí" : "No"],
      ["Escalera", $<HTMLInputElement>("design-stairs").checked && floors > 1 ? "Sí" : "No"],
      ["Estado", "Borrador de diseño"],
      ["Fecha de generación", new Date().toLocaleString()],
    ];
    const summary = $("design-print-summary");
    summary.replaceChildren();
    for (const [label, value] of details) {
      const item = document.createElement("div");
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      item.append(term, description);
      summary.append(item);
    }
    $("design-print-page").hidden = false;
    $<HTMLButtonElement>("convert-generated-dxf").hidden = false;
    $<HTMLButtonElement>("print-design").hidden = false;
    const message = "Plano generado. Puedes revisar y corregir el diseño; el aviso de aprobación profesional aparecerá al final al imprimir.";
    $("generate-design-status").textContent = message;
    toast(message, "ok", 6000);
  } catch (error) {
    $("generate-design-status").textContent = "No se pudo generar el plano.";
    fail(error);
  }
});
$<HTMLButtonElement>("convert-generated-dxf").addEventListener("click", () => {
  if (!generatedDesignDxf) {
    const message = "Genera primero el DXF del proyecto.";
    $("generate-design-status").textContent = message;
    toast(message, "bad");
    return;
  }
  if (!connected()) {
    const message = "Inicia sesión para convertir y guardar el IFC en la plataforma.";
    $("generate-design-status").textContent = message;
    toast(message, "info");
    return;
  }
  showImportStart(generatedDesignDxf);
});
$<HTMLButtonElement>("print-design").addEventListener("click", () => window.print());
$<HTMLButtonElement>("report-html").addEventListener("click", () => { void downloadSelectedConstructionReport("details"); });
$<HTMLButtonElement>("viewer-html").addEventListener("click", () => { void downloadSelectedBimViewer(); });
$<HTMLButtonElement>("report-xlsx").addEventListener("click", () => { void downloadSelectedConstructionReport("xlsx"); });
$("mv").addEventListener("change", loadSelected); $("up").addEventListener("click", () => $("file").click());
$("up-cad").addEventListener("click", () => $("cad-file").click());
$("start-cad").addEventListener("click", () => $("cad-file").click());
$("start-ifc").addEventListener("click", () => {
  selectService("draft-dxf");
  $("file").click();
});
$("start-result-ifc").addEventListener("click", () => {
  if (!validateProfessionalSubmission()) return;
  $("file").click();
});
$("start-another-cad").addEventListener("click", () => $("cad-file").click());
document.querySelectorAll<HTMLElement>(".service-card").forEach((card) => {
  card.addEventListener("click", () => {
    const service = card.dataset.service;
    if (
      service === "draft-zero"
      || service === "draft-dxf"
      || service === "professional-dxf"
      || service === "professional-ifc"
      || service === "digital-twin"
    ) {
      selectService(service);
    }
  });
});
$("start-demo").addEventListener("click", () => {
  $<HTMLSelectElement>("mv").value = "community";
  void loadSelected();
});
$<HTMLButtonElement>("convert-dwg").addEventListener("click", async () => {
  if (!validateProfessionalSubmission()) return;
  if (!connected()) {
    const message = "Inicia sesión para procesar el archivo CAD.";
    $("convert-dwg-status").textContent = message;
    toast(message, "info");
    return;
  }
  await processSelectedCad(true);
});
$<HTMLInputElement>("file").addEventListener("change", async (e) => {
  const input = e.target as HTMLInputElement, f = input.files?.[0]; if (!f) return; input.value = "";
  if (!/\.ifc$/i.test(f.name)) { const message = "Formato no compatible. Selecciona un archivo IFC."; setMsg(message); toast(message, "bad"); return; }
  if (!validateProfessionalSubmission()) return;
  try { const takeoffSelection = selectedTakeoffRuleset(f.name); const bytes = new Uint8Array(await f.arrayBuffer()); await showModel(bytes, f.name); if (!connected()) { toast("Modelo cargado solo en el visor. Inicia sesión para importarlo al gemelo.", "info"); return; }
    setMsg("Importando al gemelo digital…"); const imported = await api.importIfc(new TextDecoder().decode(bytes), f.name); toast("IFC importado al gemelo", "ok"); await refreshModels(true); await Promise.all([loadGraph(), kpis()]);
    void startImportedConversionTakeoff(imported, f.name, takeoffSelection).catch(fail);
  } catch (er) { loading(false); fail(er); }
});
$<HTMLInputElement>("cad-file").addEventListener("change", (e) => {
  const input = e.target as HTMLInputElement, file = input.files?.[0];
  if (!file) return;
  input.value = "";
  if (!/\.(?:dwg|dxf)$/i.test(file.name)) { const message = "Formato no compatible. Selecciona un archivo DWG o DXF."; setMsg(message); toast(message, "bad"); return; }
  if (isProfessionalService() && /\.dwg$/i.test(file.name)) {
    const message = "Para entrega profesional usa DXF; convierte o conserva el DWG solo como archivo fuente adjunto.";
    setMsg(message);
    toast(message, "bad", 7000);
  }
  showImportStart(file);
});
$<HTMLInputElement>("tree-search").addEventListener("input", (e) => {
  const query = (e.target as HTMLInputElement).value.trim().toLocaleLowerCase();
  if ($<HTMLSelectElement>("mv").value === "community") {
    $("ifc-tree").querySelectorAll<HTMLButtonElement>("[data-demo-category]").forEach((button) => { button.hidden = !button.textContent?.toLocaleLowerCase().includes(query); });
    return;
  }
  treeView.filter(query);
});
setInterval(() => { if (connected() && $<HTMLSelectElement>("mv").value !== "community" && !document.hidden) { kpis().catch(fail); colorize().catch(fail); } }, 30000);   // red de seguridad: lo inmediato llega por eventos
$("mv").innerHTML = '<option value="">Selecciona un modelo…</option><option value="community">Conjunto residencial completo · DEMO</option><option value="demo">IFC de ejemplo · torre_demo.ifc</option>';
if (E2E) $<HTMLSelectElement>("mv").value = "community";
setSessionUi();
void loadSelected();
if (initialSession.token) void connect(initialSession.token);

// ================= ganchos de prueba (solo con ?e2e=1) =================
if (E2E) (window as any).__bim = {
  ready: new Promise<void>((r) => ((window as any).__bimReady = r)), viewer, graph, treeView,
  selectByGlobalId, act, activateTab, stats: () => ({ ...viewer.stats(), tree: countElements(tree), graphNodes: graph.nodeCount(), health: health.size, connected: connected(), selNodeId, steps: steps.length }),
  project: (gid: string) => { const ms = viewer.byGlobal.get(gid); return ms ? viewer.project(ms) : null; },
};
