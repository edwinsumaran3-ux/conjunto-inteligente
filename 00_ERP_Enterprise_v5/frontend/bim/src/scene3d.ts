/** Visor 3D (three.js): mallas del IFC real, selección con resalte, rayos X, aislar, plano de corte, tinte por salud del gemelo y proyección a pantalla. */
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { SVGRenderer } from "three/addons/renderers/SVGRenderer.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { IfcLoadResult } from "./ifcGeometry";
import type { ExportMesh } from "./viewerExport";
import { MEP_DISCIPLINES, MEP_LAYER_COLORS, MepLayer, MepNetwork, summarizeMepLayers } from "./mep";
import { CommunityDemoScene, createCommunityDemo } from "./communityDemo";

export interface PickInfo { mesh: THREE.Mesh; globalId: string | null; expressID: number; name: string; ifcType: string; }
export interface EquipmentIdentity { globalId: string | null; expressID: number; name: string | null; ifcType: string; }
export function fitCameraPose(camera: THREE.Vector3, target: THREE.Vector3, bounds: THREE.Box3, padding = 3.4) {
  const center = bounds.getCenter(new THREE.Vector3()), size = Math.max(bounds.getSize(new THREE.Vector3()).length(), 1.5);
  const direction = camera.clone().sub(target).normalize();
  return { target: center, position: center.clone().add(direction.multiplyScalar(size * padding).add(new THREE.Vector3(0, size * 0.4, 0))) };
}
export function interactionPixelRatio(fullPixelRatio: number) {
  return Math.min(fullPixelRatio, 0.75);
}
export interface InteriorCameraView { position: THREE.Vector3; target: THREE.Vector3; }
interface InteriorPoint2 { x: number; z: number; }

export function interiorCameraViews(meshes: THREE.Mesh[]): InteriorCameraView[] {
  const points = new Map<string, THREE.Vector3>();
  let minY = Infinity, maxY = -Infinity;
  for (const mesh of meshes) {
    if (String(mesh.userData.ifcType ?? "").toUpperCase() !== "IFCSPACE") continue;
    const position = mesh.geometry.getAttribute("position");
    if (!position) continue;
    mesh.updateWorldMatrix(true, false);
    for (let i = 0; i < position.count; i++) {
      const world = new THREE.Vector3().fromBufferAttribute(position, i).applyMatrix4(mesh.matrixWorld);
      minY = Math.min(minY, world.y); maxY = Math.max(maxY, world.y);
      const key = `${Math.round(world.x * 20)}:${Math.round(world.z * 20)}`;
      if (!points.has(key)) points.set(key, world);
    }
  }
  if (points.size < 4 || !Number.isFinite(minY) || maxY - minY < 2) return [];

  const sorted = [...points.values()].map(({ x, z }) => ({ x, z })).sort((a, b) => a.x - b.x || a.z - b.z);
  const cross = (o: InteriorPoint2, a: InteriorPoint2, b: InteriorPoint2) => (a.x - o.x) * (b.z - o.z) - (a.z - o.z) * (b.x - o.x);
  const lower: InteriorPoint2[] = [], upper: InteriorPoint2[] = [];
  for (const point of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], point) <= 1e-8) lower.pop();
    lower.push(point);
  }
  for (let i = sorted.length - 1; i >= 0; i--) {
    const point = sorted[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], point) <= 1e-8) upper.pop();
    upper.push(point);
  }
  const hull = lower.slice(0, -1).concat(upper.slice(0, -1));
  if (hull.length < 3) return [];

  const minX = Math.min(...hull.map((point) => point.x)), maxX = Math.max(...hull.map((point) => point.x));
  const minZ = Math.min(...hull.map((point) => point.z)), maxZ = Math.max(...hull.map((point) => point.z));
  const width = maxX - minX, depth = maxZ - minZ;
  if (width < 0.8 || depth < 0.8) return [];
  const center = hull.reduce((sum, point) => ({ x: sum.x + point.x / hull.length, z: sum.z + point.z / hull.length }), { x: 0, z: 0 });
  const eyeY = Math.min(minY + 1.6, maxY - 0.2);
  const inset = Math.min(0.35, Math.min(width, depth) * 0.3);
  const candidates = [
    { x: minX, z: minZ }, { x: maxX, z: minZ },
    { x: maxX, z: maxZ }, { x: minX, z: maxZ },
  ];
  const selected: InteriorPoint2[] = [];
  for (const corner of candidates) {
    const nearest = hull
      .filter((point) => selected.every((existing) => Math.hypot(existing.x - point.x, existing.z - point.z) > 0.25))
      .sort((a, b) => Math.hypot(a.x - corner.x, a.z - corner.z) - Math.hypot(b.x - corner.x, b.z - corner.z))[0];
    if (nearest) selected.push(nearest);
  }
  if (selected.length < 2) return [];
  const target = new THREE.Vector3(center.x, eyeY, center.z);
  return selected.map((point) => {
    const towardCenter = Math.min(1, inset / Math.max(Math.hypot(center.x - point.x, center.z - point.z), 1e-6));
    return {
      position: new THREE.Vector3(point.x + (center.x - point.x) * towardCenter, eyeY, point.z + (center.z - point.z) * towardCenter),
      target: target.clone(),
    };
  });
}
const SHELL = ["ifcwall", "ifcwallstandardcase", "ifcslab", "ifcroof", "ifccovering", "ifccurtainwall", "ifcwindow", "ifcdoor", "ifcplate", "ifcstair"];
const IFC_PREVIEW_COLORS: [RegExp, number][] = [
  [/ifcwall|ifcplate|ifcdoor/i, 0xc3cec7],
  [/ifcslab|ifcroof|ifcstair/i, 0x899991],
  [/ifcwindow|ifccurtainwall/i, 0x72a6aa],
  [/ifcpump|ifcvalve|ifcflowsegment/i, 0x528579],
  [/ifctank|ifcstorage/i, 0xa0ada7],
];
const ROOF_PREVIEW_OPACITY = 0.32;

export function ifcMaterialPreview(
  ifcType: string,
  baseOpacity: number,
  xray: boolean,
  selected: boolean,
  predefinedType = "",
) {
  const type = ifcType.toUpperCase();
  const slabRoof = type === "IFCSLAB" && predefinedType.toUpperCase() === "ROOF";
  const coveringRoof = type === "IFCCOVERING" && predefinedType.toUpperCase() === "ROOFING";
  const shell = SHELL.includes(type.toLowerCase());
  const ghost = xray && shell && !selected;
  const equip = xray && !shell;
  const translucentRoof = (/^IFCROOF/i.test(type) || slabRoof || coveringRoof) && !xray;
  return {
    transparent: ghost || equip || translucentRoof || baseOpacity < 1,
    opacity: ghost ? 0.14 : equip ? 0.999 : translucentRoof ? Math.min(baseOpacity, ROOF_PREVIEW_OPACITY) : baseOpacity,
    depthWrite: !ghost && !translucentRoof,
    renderOrder: equip ? 5 : translucentRoof ? 1 : 0,
  };
}

export function ifcDisplayColor(ifcType: string, source: THREE.Color): THREE.Color {
  const rgb = [source.r, source.g, source.b], neutralWhite = Math.min(...rgb) >= 0.999 && Math.max(...rgb) - Math.min(...rgb) < 0.001;
  if (!neutralWhite) return source.clone();
  if (/^ifcwall/i.test(ifcType)) return source.clone();
  const fallback = IFC_PREVIEW_COLORS.find(([pattern]) => pattern.test(ifcType));
  return new THREE.Color(fallback?.[1] ?? 0x77877f);
}

export function ifcFacadeColor(ifcType: string, source: THREE.Color, facadeColor: number): THREE.Color {
  return /^ifcwall/i.test(ifcType) ? new THREE.Color(facadeColor) : ifcDisplayColor(ifcType, source);
}

export function createEquipmentProxyMeshes(identity: EquipmentIdentity, bounds: THREE.Box3): THREE.Mesh[] {
  const type = identity.ifcType.toLowerCase();
  if (type !== "ifcpump" && type !== "ifctank") return [];
  const size = bounds.getSize(new THREE.Vector3());
  if (size.x <= 0 || size.y <= 0 || size.z <= 0) return [];
  const center = bounds.getCenter(new THREE.Vector3()), meshes: THREE.Mesh[] = [];
  const materials = {
    enamel: new THREE.MeshStandardMaterial({ color: type === "ifcpump" ? 0x286d9b : 0x63868c, metalness: 0.52, roughness: 0.3 }),
    highlight: new THREE.MeshStandardMaterial({ color: 0x9bb7bb, metalness: 0.78, roughness: 0.25 }),
    dark: new THREE.MeshStandardMaterial({ color: 0x24343b, metalness: 0.55, roughness: 0.42 }),
    base: new THREE.MeshStandardMaterial({ color: 0x34484c, metalness: 0.68, roughness: 0.38 }),
  };
  const add = (geometry: THREE.BufferGeometry, material: THREE.Material, position: THREE.Vector3, rotation?: THREE.Euler, scale?: THREE.Vector3) => {
    const mesh = new THREE.Mesh(geometry, material); mesh.position.copy(position);
    if (rotation) mesh.rotation.copy(rotation); if (scale) mesh.scale.copy(scale);
    mesh.castShadow = true; mesh.receiveShadow = true; meshes.push(mesh); return mesh;
  };
  const box = (width: number, height: number, depth: number, position: THREE.Vector3, material = materials.base) => add(new THREE.BoxGeometry(width, height, depth), material, position);
  const cylinder = (radius: number, length: number, position: THREE.Vector3, axis: "x" | "y" | "z" = "y", material = materials.highlight, radial = 24) => {
    const rotation = axis === "x" ? new THREE.Euler(0, 0, Math.PI / 2) : axis === "z" ? new THREE.Euler(Math.PI / 2, 0, 0) : new THREE.Euler();
    return add(new THREE.CylinderGeometry(radius, radius, length, radial), material, position, rotation);
  };
  const ring = (radius: number, tube: number, position: THREE.Vector3, plane: "x" | "y" | "z" = "y") => {
    const rotation = plane === "x" ? new THREE.Euler(0, Math.PI / 2, 0) : plane === "y" ? new THREE.Euler(Math.PI / 2, 0, 0) : new THREE.Euler();
    return add(new THREE.TorusGeometry(radius, tube, 8, 32), materials.highlight, position, rotation);
  };

  if (type === "ifcpump") {
    const depth = Math.min(size.x, size.z), height = size.y;
    const shaftAxis: "x" | "z" = size.x >= size.z ? "x" : "z";
    const shaft = height * 0.19, caseRadius = Math.min(height * 0.23, depth * 0.29), floor = bounds.min.y;
    const baseY = floor + height * 0.06, shaftY = floor + height * 0.49;
    const x0 = center.x, z0 = center.z, baseLength = size.x * 0.9, baseDepth = size.z * 0.78;
    const pipeRadius = Math.min(height * 0.045, caseRadius * 0.2);
    const flange = (axis: "x" | "y" | "z", position: THREE.Vector3, radius: number) => {
      const thickness = Math.min(height * 0.035, radius * 0.32);
      cylinder(radius, thickness, position, axis, materials.highlight, 32);
      ring(radius * 0.92, thickness * 0.22, position, axis);
      for (let bolt = 0; bolt < 8; bolt++) {
        const angle = (bolt / 8) * Math.PI * 2, offset = radius * 0.76;
        const point = axis === "x"
          ? new THREE.Vector3(position.x, position.y + Math.cos(angle) * offset, position.z + Math.sin(angle) * offset)
          : axis === "y"
            ? new THREE.Vector3(position.x + Math.cos(angle) * offset, position.y, position.z + Math.sin(angle) * offset)
            : new THREE.Vector3(position.x + Math.cos(angle) * offset, position.y + Math.sin(angle) * offset, position.z);
        cylinder(thickness * 0.22, thickness * 1.2, point, axis, materials.dark, 8);
      }
    };
    box(baseLength, height * 0.055, baseDepth, new THREE.Vector3(x0, baseY, z0));
    for (const dx of [-0.34, 0.34]) for (const dz of [-0.24, 0.24]) {
      cylinder(height * 0.035, height * 0.19, new THREE.Vector3(x0 + size.x * dx, floor + height * 0.16, z0 + size.z * dz), "y", materials.dark, 12);
    }
    if (shaftAxis === "x") {
      const motorLength = size.x * 0.39, motorX = x0 - size.x * 0.19;
      cylinder(shaft, motorLength, new THREE.Vector3(motorX, shaftY, z0), "x", materials.enamel, 32);
      cylinder(shaft * 0.82, height * 0.09, new THREE.Vector3(motorX - motorLength * 0.49, shaftY, z0), "x", materials.dark, 32);
      cylinder(shaft * 0.9, height * 0.08, new THREE.Vector3(motorX + motorLength * 0.49, shaftY, z0), "x", materials.highlight, 32);
      for (const offset of [-0.11, -0.03, 0.05, 0.13]) ring(shaft * 0.92, height * 0.018, new THREE.Vector3(motorX + size.x * offset, shaftY, z0), "x");
      cylinder(shaft * 0.38, size.x * 0.18, new THREE.Vector3(x0 + size.x * 0.04, shaftY, z0), "x", materials.highlight, 24);
      const caseCenter = new THREE.Vector3(x0 + size.x * 0.23, shaftY, z0);
      add(new THREE.SphereGeometry(1, 32, 24), materials.enamel, caseCenter, undefined, new THREE.Vector3(caseRadius * 1.48, caseRadius * 1.22, caseRadius * 1.15));
      cylinder(caseRadius * 0.78, height * 0.075, new THREE.Vector3(x0 + size.x * 0.34, shaftY, z0), "x", materials.highlight, 32);
      cylinder(caseRadius * 0.2, height * 0.23, new THREE.Vector3(x0 + size.x * 0.23, floor + height * 0.79, z0), "y", materials.highlight, 20);
      cylinder(caseRadius * 0.33, height * 0.035, new THREE.Vector3(x0 + size.x * 0.23, floor + height * 0.91, z0), "y", materials.dark, 24);
      cylinder(caseRadius * 0.2, height * 0.16, new THREE.Vector3(x0 + size.x * 0.23, floor + height * 0.22, z0), "y", materials.highlight, 20);
      box(height * 0.19, height * 0.13, depth * 0.32, new THREE.Vector3(motorX, floor + height * 0.78, z0), materials.base);
      flange("x", new THREE.Vector3(x0 + size.x * 0.38, shaftY, z0), pipeRadius * 1.65);
      cylinder(pipeRadius, size.x * 0.13, new THREE.Vector3(x0 + size.x * 0.42, shaftY, z0), "x", materials.base);
      flange("x", new THREE.Vector3(x0 - size.x * 0.39, shaftY, z0), pipeRadius * 1.65);
      cylinder(pipeRadius, size.x * 0.12, new THREE.Vector3(x0 - size.x * 0.43, shaftY, z0), "x", materials.base);
      const riser = new THREE.Vector3(x0 + size.x * 0.23, floor + height * 0.83, z0);
      cylinder(pipeRadius, height * 0.16, new THREE.Vector3(riser.x, floor + height * 0.78, riser.z), "y", materials.base);
      flange("y", new THREE.Vector3(riser.x, floor + height * 0.94, riser.z), pipeRadius * 1.65);
      ring(pipeRadius * 1.6, height * 0.012, new THREE.Vector3(riser.x, floor + height * 0.82, riser.z), "x");
      const gauge = new THREE.Vector3(x0 + size.x * 0.24, floor + height * 0.67, z0 + size.z * 0.2);
      cylinder(height * 0.055, height * 0.025, gauge, "z", materials.highlight, 24);
      ring(height * 0.055, height * 0.009, gauge, "z");
      cylinder(height * 0.007, height * 0.03, new THREE.Vector3(gauge.x, gauge.y, gauge.z + height * 0.015), "z", materials.dark, 8);
    } else {
      const motorLength = size.z * 0.39, motorZ = z0 - size.z * 0.19;
      cylinder(shaft, motorLength, new THREE.Vector3(x0, shaftY, motorZ), "z", materials.enamel, 32);
      cylinder(shaft * 0.82, height * 0.09, new THREE.Vector3(x0, shaftY, motorZ - motorLength * 0.49), "z", materials.dark, 32);
      cylinder(shaft * 0.9, height * 0.08, new THREE.Vector3(x0, shaftY, motorZ + motorLength * 0.49), "z", materials.highlight, 32);
      for (const offset of [-0.11, -0.03, 0.05, 0.13]) ring(shaft * 0.92, height * 0.018, new THREE.Vector3(x0, shaftY, motorZ + size.z * offset), "z");
      cylinder(shaft * 0.38, size.y * 0.18, new THREE.Vector3(x0, shaftY, z0 + size.z * 0.04), "z", materials.highlight, 24);
      add(new THREE.SphereGeometry(1, 32, 24), materials.enamel, new THREE.Vector3(x0, shaftY, z0 + size.z * 0.23), undefined, new THREE.Vector3(caseRadius * 1.15, caseRadius * 1.22, caseRadius * 1.48));
      cylinder(caseRadius * 0.2, height * 0.23, new THREE.Vector3(x0, floor + height * 0.79, z0 + size.z * 0.23), "y", materials.highlight, 20);
      const caseCenter = new THREE.Vector3(x0, shaftY, z0 + size.z * 0.23);
      box(depth * 0.28, height * 0.13, height * 0.19, new THREE.Vector3(x0, floor + height * 0.78, motorZ), materials.base);
      flange("z", new THREE.Vector3(x0, shaftY, z0 + size.z * 0.39), pipeRadius * 1.65);
      cylinder(pipeRadius, size.z * 0.13, new THREE.Vector3(x0, shaftY, z0 + size.z * 0.43), "z", materials.base);
      flange("z", new THREE.Vector3(x0, shaftY, z0 - size.z * 0.39), pipeRadius * 1.65);
      cylinder(pipeRadius, size.z * 0.12, new THREE.Vector3(x0, shaftY, z0 - size.z * 0.43), "z", materials.base);
      const riser = new THREE.Vector3(x0, floor + height * 0.83, caseCenter.z);
      cylinder(pipeRadius, height * 0.16, new THREE.Vector3(riser.x, floor + height * 0.78, riser.z), "y", materials.base);
      flange("y", new THREE.Vector3(riser.x, floor + height * 0.94, riser.z), pipeRadius * 1.65);
      ring(pipeRadius * 1.6, height * 0.012, new THREE.Vector3(riser.x, floor + height * 0.82, riser.z), "z");
      const gauge = new THREE.Vector3(x0 + size.x * 0.2, floor + height * 0.67, z0 + size.z * 0.25);
      cylinder(height * 0.055, height * 0.025, gauge, "x", materials.highlight, 24);
      ring(height * 0.055, height * 0.009, gauge, "x");
      cylinder(height * 0.007, height * 0.03, new THREE.Vector3(gauge.x + height * 0.015, gauge.y, gauge.z), "x", materials.dark, 8);
    }
  } else {
    const radius = Math.min(size.x, size.z) * 0.34, floor = bounds.min.y, bodyHeight = size.y * 0.73;
    cylinder(radius, bodyHeight, new THREE.Vector3(center.x, floor + size.y * 0.51, center.z), "y", materials.enamel, 40);
    cylinder(radius * 1.07, size.y * 0.045, new THREE.Vector3(center.x, floor + size.y * 0.145, center.z), "y", materials.dark, 40);
    cylinder(radius * 1.07, size.y * 0.045, new THREE.Vector3(center.x, floor + size.y * 0.875, center.z), "y", materials.highlight, 40);
    for (const level of [0.29, 0.47, 0.65, 0.82]) ring(radius * 1.015, size.y * 0.012, new THREE.Vector3(center.x, floor + size.y * level, center.z));
    cylinder(radius * 0.28, size.y * 0.15, new THREE.Vector3(center.x, floor + size.y * 0.925, center.z), "y", materials.highlight, 24);
    for (const dx of [-0.67, 0.67]) for (const dz of [-0.67, 0.67]) {
      cylinder(size.y * 0.026, size.y * 0.25, new THREE.Vector3(center.x + radius * dx, floor + size.y * 0.13, center.z + radius * dz), "y", materials.dark, 12);
    }
    cylinder(radius * 0.11, size.y * 0.42, new THREE.Vector3(center.x + radius * 1.02, floor + size.y * 0.52, center.z), "y", materials.highlight, 12);
  }
  return meshes;
}

export class Viewer {
  scene = new THREE.Scene(); cam = new THREE.PerspectiveCamera(50, 1, 0.1, 5000); renderer: THREE.WebGLRenderer | null = null; controls: OrbitControls;
  group: THREE.Group | null = null; byGlobal = new Map<string, THREE.Mesh[]>(); byExpress = new Map<number, THREE.Mesh[]>();
  private mepSummary = summarizeMepLayers({ systems: [], components: [], connections: [] });
  private communityDemo: CommunityDemoScene | null = null;
  private fallbackRenderer: SVGRenderer | null = null;
  private fallbackContext: CanvasRenderingContext2D | null = null;
  private fallbackDemoGroup: THREE.Group | null = null;
  private fallbackMaterials = new Map<number, THREE.MeshBasicMaterial>();
  private fallbackActors: { source: THREE.Object3D; target: THREE.Group }[] = [];
  private demoViewZone = "site";
  private lastFallbackDraw = 0;
  private mepVisibility = Object.fromEntries(MEP_DISCIPLINES.map((layer) => [layer, true])) as Record<MepLayer, boolean>;
  private fullPixelRatio = 1;
  private interactionPixelRatioTimer: number | null = null;
  selected: THREE.Mesh[] = []; wire = false; xray = false; isolate = false; section: number | null = null; facadeColor = 0xffffff;
  homePos = new THREE.Vector3(18, 14, 18); homeTarget = new THREE.Vector3(); bounds = new THREE.Box3(); frames = 0;
  private interior: { spaceExpressID: number; views: InteriorCameraView[]; index: number; savedPosition: THREE.Vector3; savedTarget: THREE.Vector3; savedFov: number; controlsEnabled: boolean; yaw: number; pitch: number } | null = null;
  private interiorPointer: { id: number; x: number; y: number } | null = null;
  private clip = new THREE.Plane(new THREE.Vector3(0, -1, 0), 100); private ray = new THREE.Raycaster(); private v = new THREE.Vector3(); private dirty = true;

  constructor(private canvas: HTMLCanvasElement, private host: HTMLElement) {
    try {
      const renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: true,
        powerPreference: "high-performance",
        stencil: false,
        preserveDrawingBuffer: false,
      });
      renderer.localClippingEnabled = true;
      renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.9;
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.shadowMap.enabled = false;
      const gl = renderer.getContext();
      const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
      const gpuName = debugInfo ? String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL)) : "";
      const softwareGpu = /swiftshader|llvmpipe|software|basic render/i.test(gpuName);
      this.fullPixelRatio = Math.min(window.devicePixelRatio || 1, softwareGpu ? 0.85 : 1.5);
      renderer.setPixelRatio(this.fullPixelRatio);
      if (softwareGpu) console.info("GPU de software detectada; se limita la resolución del visor para mejorar la fluidez.");
      this.renderer = renderer;
    } catch (error) {
      console.warn("WebGL no está disponible; se activará el renderizador 3D SVG.", error);
      try {
        this.fallbackRenderer = new SVGRenderer();
        this.fallbackRenderer.setQuality("low");
        this.fallbackRenderer.domElement.setAttribute("aria-label", "Vista BIM 3D compatible sin WebGL");
        host.append(this.fallbackRenderer.domElement);
        host.classList.add("viewer-fallback-svg");
      } catch (svgError) {
        console.warn("No se pudo iniciar el renderizador SVG; se usará el plano esquemático 2D.", svgError);
        this.fallbackContext = canvas.getContext("2d");
        if (!this.fallbackContext) throw new Error("No fue posible iniciar WebGL, SVG ni el modo de visualización 2D.");
        host.classList.add("viewer-fallback-2d");
      }
    }
    this.scene.background = new THREE.Color(0x9fbad0);
    this.scene.fog = new THREE.Fog(0x9fbad0, 280, 1000);
    if (this.renderer) {
      const environment = new RoomEnvironment();
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      this.scene.environment = pmrem.fromScene(environment, 0.04).texture;
      this.scene.environmentIntensity = 0.48;
      environment.dispose();
      pmrem.dispose();
    }
    const sunDirection = new THREE.Vector3().setFromSphericalCoords(1, THREE.MathUtils.degToRad(52), THREE.MathUtils.degToRad(140));
    this.cam.position.copy(this.homePos);
    this.controls = new OrbitControls(this.cam, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.07;
    this.controls.addEventListener("start", () => {
      if (this.interactionPixelRatioTimer !== null) window.clearTimeout(this.interactionPixelRatioTimer);
      if (this.renderer) {
        this.renderer.setPixelRatio(interactionPixelRatio(this.fullPixelRatio));
        this.dirty = true;
      }
    });
    this.controls.addEventListener("end", () => {
      if (this.interactionPixelRatioTimer !== null) window.clearTimeout(this.interactionPixelRatioTimer);
      this.interactionPixelRatioTimer = window.setTimeout(() => {
        this.interactionPixelRatioTimer = null;
        if (this.renderer) {
          this.renderer.setPixelRatio(this.fullPixelRatio);
          this.dirty = true;
        }
      }, 320);
    });
    this.controls.addEventListener("change", () => (this.dirty = true));
    canvas.addEventListener("pointerdown", (event) => {
      if (!this.interior || event.button !== 0) return;
      this.interiorPointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
      canvas.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!this.interiorPointer || this.interiorPointer.id !== event.pointerId || !this.interior) return;
      const dx = event.clientX - this.interiorPointer.x, dy = event.clientY - this.interiorPointer.y;
      this.interiorPointer.x = event.clientX; this.interiorPointer.y = event.clientY;
      this.interior.yaw -= dx * 0.004;
      this.interior.pitch = THREE.MathUtils.clamp(this.interior.pitch + dy * 0.004, -Math.PI * 0.48, Math.PI * 0.48);
      this.updateInteriorDirection();
      event.preventDefault();
    });
    const stopInteriorDrag = (event: PointerEvent) => {
      if (this.interiorPointer?.id === event.pointerId) this.interiorPointer = null;
    };
    canvas.addEventListener("pointerup", stopInteriorDrag);
    canvas.addEventListener("pointercancel", stopInteriorDrag);
    canvas.addEventListener("wheel", (event) => {
      if (!this.interior) return;
      this.cam.fov = THREE.MathUtils.clamp(this.cam.fov + Math.sign(event.deltaY) * 2.5, 35, 90);
      this.cam.updateProjectionMatrix(); this.dirty = true; event.preventDefault();
    }, { passive: false });
    this.scene.add(new THREE.HemisphereLight(0xcfe3ff, 0x52635e, 1.05));
    const sun = new THREE.DirectionalLight(0xfff1dd, 1.55);
    sun.position.copy(sunDirection).multiplyScalar(260);
    this.scene.add(sun);
    const fill = new THREE.DirectionalLight(0xc9e6df, 0.38); fill.position.set(-120, 90, -100); this.scene.add(fill);
    const grid = new THREE.GridHelper(80, 80, 0x64736e, 0x3c4945); (grid.material as THREE.Material).transparent = true; (grid.material as THREE.Material).opacity = 0.32; (grid.material as THREE.Material).depthWrite = false; this.scene.add(grid);
    new ResizeObserver(() => this.resize()).observe(host); this.resize();
    document.addEventListener("visibilitychange", () => { if (!document.hidden) this.dirty = true; });
    const loop = (now: number) => {
      if (document.hidden) { requestAnimationFrame(loop); return; }
      this.controls.update();
      if (this.communityDemo) {
        this.communityDemo.update(now);
        if (this.fallbackRenderer) this.syncSvgActors();
        if (this.renderer || this.fallbackRenderer && now - this.lastFallbackDraw >= 350) this.dirty = true;
      }
      if (this.dirty) {
        if (this.renderer) this.renderer.render(this.scene, this.cam);
        else if (this.fallbackRenderer) {
          this.fallbackRenderer.render(this.scene, this.cam);
          this.lastFallbackDraw = now;
        }
        else this.drawFallback();
        this.dirty = false;
        this.frames++;
      }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }
  resize() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    if (this.renderer) this.renderer.setSize(w, h, false);
    else if (this.fallbackRenderer) this.fallbackRenderer.setSize(w, h);
    else {
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      this.canvas.width = Math.round(w * pixelRatio);
      this.canvas.height = Math.round(h * pixelRatio);
      this.fallbackContext?.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    }
    this.cam.aspect = w / h; this.cam.updateProjectionMatrix(); this.dirty = true;
  }
  private drawFallback() {
    const ctx = this.fallbackContext, group = this.group;
    if (!ctx || !group) return;
    const width = this.host.clientWidth, height = this.host.clientHeight;
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const background = ctx.createLinearGradient(0, 0, 0, height);
    background.addColorStop(0, "#192a35");
    background.addColorStop(1, "#101c25");
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, width, height);
    if (!this.communityDemo) {
      ctx.textAlign = "center";
      ctx.fillStyle = "#eef5f1";
      ctx.font = "600 16px system-ui, sans-serif";
      ctx.fillText("La visualización de modelos IFC requiere WebGL.", width / 2, height / 2 - 8);
      ctx.fillStyle = "#a9c2c6";
      ctx.font = "13px system-ui, sans-serif";
      ctx.fillText("Selecciona «Conjunto residencial completo · DEMO» para ver la escena esquemática 2D.", width / 2, height / 2 + 20);
      ctx.textAlign = "start";
      return;
    }
    ctx.font = "600 15px system-ui, sans-serif";
    ctx.fillStyle = "#eef5f1";
    const heading = this.demoViewZone === "utilities"
      ? "INFRAESTRUCTURA TÉCNICA · DEMO"
      : this.demoViewZone.startsWith("tower-")
        ? `EDIFICIO ${this.demoViewZone.slice(-1).toUpperCase()} · DEMO`
        : this.demoViewZone.startsWith("basement") || this.demoViewZone === "basements"
          ? "ESTACIONAMIENTOS Y SERVICIOS · DEMO"
          : "CONJUNTO RESIDENCIAL · VISTA ESQUEMÁTICA";
    ctx.fillText(heading, 24, 70);
    ctx.font = "12px system-ui, sans-serif";
    ctx.fillStyle = "#a9c2c6";
    ctx.fillText("Modo de compatibilidad 2D · WebGL no disponible en este navegador", 24, 89);
    const left = 35, top = 106, hasSidePanel = width >= 760 || this.demoViewZone === "utilities" && width >= 500;
    const mapWidth = hasSidePanel
      ? width >= 760 ? Math.min(width * 0.66, width - 245) : width * 0.42
      : Math.max(220, width - 70);
    const mapHeight = Math.max(190, height - (hasSidePanel ? 146 : 195));
    const mapX = (x: number) => left + ((x + 92) / 184) * mapWidth;
    const mapY = (z: number) => top + ((z + 74) / 148) * mapHeight;
    ctx.fillStyle = "#345343";
    ctx.fillRect(left, top, mapWidth, mapHeight);
    ctx.strokeStyle = "#71847a";
    ctx.lineWidth = 2;
    ctx.strokeRect(left, top, mapWidth, mapHeight);

    ctx.strokeStyle = "#29343a";
    ctx.lineWidth = Math.max(12, mapWidth * 0.055);
    ctx.strokeRect(mapX(-79), mapY(-62), mapX(79) - mapX(-79), mapY(62) - mapY(-62));
    ctx.strokeStyle = "#c5b989";
    ctx.lineWidth = 1;
    ctx.setLineDash([8, 8]);
    ctx.strokeRect(mapX(-79), mapY(-62), mapX(79) - mapX(-79), mapY(62) - mapY(-62));
    ctx.setLineDash([]);

    const towers = [-38, 0, 38];
    for (let index = 0; index < towers.length; index++) {
      const x = towers[index], active = this.demoViewZone === `tower-${String.fromCharCode(97 + index)}`;
      const px = mapX(x - 13), py = mapY(-32), pw = mapX(x + 13) - px, ph = mapY(-8) - py;
      ctx.fillStyle = active ? "#d9b866" : "#c8d3ce";
      ctx.fillRect(px, py, pw, ph);
      ctx.strokeStyle = active ? "#ffe39b" : "#edf5ef";
      ctx.lineWidth = active ? 3 : 1;
      ctx.strokeRect(px, py, pw, ph);
      ctx.fillStyle = "#19282c";
      ctx.font = "600 11px system-ui, sans-serif";
      ctx.fillText(`TORRE ${String.fromCharCode(65 + index)}`, px + 5, py + 16);
    }

    const markers: { zone: string; x: number; z: number; color: string; label: string }[] = [
      { zone: "amenities", x: 49, z: 39, color: "#39b8c2", label: "Piscina" },
      { zone: "amenities", x: -57, z: 38, color: "#bb91db", label: "Deportes" },
      { zone: "landscape", x: 0, z: 16, color: "#94cf78", label: "Parque" },
      { zone: "security", x: 0, z: -55, color: "#e8a64d", label: "Acceso" },
      { zone: "utilities", x: 63, z: -20, color: "#f0cf63", label: "Subestación" },
      { zone: "utilities", x: 67, z: -30, color: "#e98759", label: "Generadores" },
      { zone: "utilities", x: -65, z: 13, color: "#e0c65b", label: "Gas" },
      { zone: "utilities", x: -65, z: 33, color: "#55b6cf", label: "Pozos y bombeo" },
      { zone: "basements", x: 14, z: -44, color: "#83a7bd", label: "Sótanos B1–B3" },
    ];
    for (const marker of markers) {
      const active = this.demoViewZone === marker.zone
        || this.demoViewZone === "utilities" && marker.zone === "utilities"
        || this.demoViewZone === "site";
      const px = mapX(marker.x), py = mapY(marker.z);
      ctx.beginPath();
      ctx.fillStyle = marker.color;
      ctx.globalAlpha = active ? 1 : 0.35;
      ctx.arc(px, py, active ? 7 : 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
      if (active) {
        ctx.font = "10px system-ui, sans-serif";
        ctx.fillStyle = "#f4f4e9";
        ctx.fillText(marker.label, px + 9, py + 4);
      }
    }

    const summaries = this.demoViewZone === "utilities"
      ? ["Subestación y transformación", "Tableros y distribución", "Generadores · ATS · UPS", "Gas: almacenamiento y red", "Pozos, filtros y bombas", "Elevadores por torre", "Alarmas y rociadores", "Hidrantes y ventilación"]
      : this.demoViewZone.startsWith("basement")
        ? ["3 sótanos", "100 plazas por nivel", "300 plazas total", "Bombas de achique", "Ventilación y tableros"]
        : this.demoViewZone.startsWith("tower-")
          ? ["14 pisos residenciales", "4 departamentos por piso", "Ascensores y montantes", "Gas, electricidad e incendio"]
          : ["3 edificios · 14 pisos", "168 departamentos", "300 estacionamientos", "Amenidades y jardines", "Sistemas técnicos DEMO"];
    if (hasSidePanel) {
      const panelX = left + mapWidth + 26, panelWidth = width - panelX - 24;
      ctx.fillStyle = "#23343c";
      ctx.fillRect(panelX, top, panelWidth, mapHeight);
      ctx.fillStyle = "#eff5ef";
      ctx.font = "600 13px system-ui, sans-serif";
      ctx.fillText(this.demoViewZone === "utilities" ? "INFRAESTRUCTURA" : "ESCENARIO DEMO", panelX + 14, top + 25);
      ctx.font = "11px system-ui, sans-serif";
      summaries.forEach((line, index) => {
        const y = top + 54 + index * 25;
        ctx.fillStyle = index < 3 ? "#78d3af" : "#b8c8c4";
        ctx.fillText("• " + line, panelX + 12, y);
      });
    } else {
      const panelTop = top + mapHeight + 10;
      ctx.fillStyle = "#23343c";
      ctx.fillRect(left, panelTop, mapWidth, 48);
      ctx.font = "10px system-ui, sans-serif";
      summaries.slice(0, 4).forEach((line, index) => {
        const column = index % 2, row = Math.floor(index / 2);
        ctx.fillStyle = index < 2 ? "#78d3af" : "#b8c8c4";
        ctx.fillText("• " + line, left + 10 + column * (mapWidth / 2), panelTop + 18 + row * 20);
      });
    }
    ctx.fillStyle = "#879a9d";
    ctx.font = "10px system-ui, sans-serif";
    ctx.fillText("Representación ilustrativa; no es diseño constructivo.", left, height - 17);
  }
  invalidate() { this.dirty = true; }

  private createSvgDemo(source: CommunityDemoScene) {
    const root = new THREE.Group();
    root.name = "Conjunto DEMO simplificado para render SVG 3D";
    const material = (color: number) => {
      let result = this.fallbackMaterials.get(color);
      if (!result) {
        result = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide });
        this.fallbackMaterials.set(color, result);
      }
      return result;
    };
    const box = (label: string, dims: [number, number, number], pos: [number, number, number], color: number, zone: string, category: string, utility = false) => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(...dims), material(color));
      mesh.position.set(...pos);
      mesh.userData = { demo: true, demoId: label, demoZone: zone, demoLabel: label, demoCategory: category, name: label, ifcType: category, demoUtility: utility };
      root.add(mesh);
      return mesh;
    };
    const cylinder = (label: string, radius: number, height: number, pos: [number, number, number], color: number, zone: string, category: string, utility = false) => {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, height, 10), material(color));
      mesh.position.set(...pos);
      mesh.userData = { demo: true, demoId: label, demoZone: zone, demoLabel: label, demoCategory: category, name: label, ifcType: category, demoUtility: utility };
      root.add(mesh);
      return mesh;
    };

    box("Base del conjunto", [184, 0.3, 144], [0, -0.5, 0], 0x42634d, "surface", "Área común");
    for (const [label, dims, pos] of [
      ["Vía perimetral norte", [166, 0.16, 8], [0, -0.27, -62]],
      ["Vía perimetral sur", [166, 0.16, 8], [0, -0.27, 62]],
      ["Vía perimetral oeste", [8, 0.16, 116], [-79, -0.27, 0]],
      ["Vía perimetral este", [8, 0.16, 116], [79, -0.27, 0]],
    ] as const) box(label, [...dims], [...pos], 0x303a3e, "road", "Vía vehicular");

    const towers: [number, string, string][] = [[-38, "A", "tower-a"], [0, "B", "tower-b"], [38, "C", "tower-c"]];
    for (const [x, letter, zone] of towers) {
      box(`Edificio ${letter} · volumen arquitectónico`, [22, 40, 22], [x, 20, -20], 0xd8d9cc, zone, `Edificio ${letter}`);
      box(`Edificio ${letter} · núcleo de ascensores`, [5, 40.5, 5], [x, 20.25, -20], 0x8c9991, zone, "Ascensores");
      for (let floor = 0; floor < 14; floor++) {
        const y = 2.4 + floor * 2.68;
        box(`Fachada acristalada torre ${letter} · nivel ${floor + 1}`, [18, 1.55, 0.18], [x, y, -8.88], 0x6da6af, zone, "Fachada");
        for (const side of [-1, 1]) {
          box(`Ventana torre ${letter} · nivel ${floor + 1}`, [0.18, 1.45, 7.8], [x + side * 10.9, y, -20], 0x74aab1, zone, "Ventana");
        }
        box(`Balcón torre ${letter} · nivel ${floor + 1}`, [20, 0.16, 1.1], [x, y - 0.88, -8.25], 0x99b9ad, zone, "Balcón");
        if (floor % 2 === 0) {
          box(`Tablero eléctrico torre ${letter} · nivel ${floor + 1}`, [0.62, 1, 0.35], [x + 8.7, y, -9], 0xe7bd43, zone, "Tablero eléctrico", true);
        }
      }
      box(`Cubierta técnica torre ${letter}`, [23, 0.7, 23], [x, 40.4, -20], 0x687a72, zone, "Cubierta");
      box(`Máquina de ascensor torre ${letter}`, [3.4, 1.8, 3], [x + 5, 42, -20], 0x7d9690, zone, "Ascensores", true);
      cylinder(`Tanque elevado torre ${letter}`, 1.25, 2.6, [x - 5, 42, -20], 0x5ca8b6, zone, "Tanque elevado");
      cylinder(`Montante eléctrica torre ${letter}`, 0.16, 36, [x + 9.5, 20, -27], 0xe2bb49, zone, "Canalización eléctrica", true);
      cylinder(`Montante contra incendios torre ${letter}`, 0.16, 36, [x + 8.5, 20, -29], 0xc65347, zone, "Red contra incendios", true);
      cylinder(`Montante de gas torre ${letter}`, 0.13, 36, [x + 10, 20, -25], 0xd2b449, zone, "Red de gas", true);
    }

    for (let level = 0; level < 3; level++) {
      const y = -1.05 - level * 3.2;
      box(`Losa de estacionamiento B${level + 1}`, [88, 0.42, 70], [0, y, -20], 0x65736f, `basement-${level + 1}`, "Estacionamiento");
      for (let column = 0; column < 5; column++) {
        box(`Pilar B${level + 1} · ${column + 1}`, [0.7, 2.8, 0.7], [-32 + column * 16, y - 1.55, -20], 0xc4c9bd, `basement-${level + 1}`, "Estructura");
      }
      box(`Cuarto de bombeo B${level + 1}`, [10, 2.5, 7], [14, y - 0.2, -44], 0xb9c9c1, `basement-${level + 1}`, "Centro de máquinas");
      cylinder(`Bomba de achique B${level + 1}`, 0.72, 1.6, [12, y - 0.3, -43], 0x4ca3b1, `basement-${level + 1}`, "Bombeo de achique");
    }

    box("Piscina", [22, 0.7, 12], [49, 0.1, 39], 0x36aabd, "amenities", "Piscina");
    box("Cancha sintética", [28, 0.35, 18], [-56, 0.12, 35], 0x39845e, "amenities", "Cancha sintética");
    box("Cancha de tenis", [24, 0.3, 12], [-55, 0.1, 12], 0x557c70, "amenities", "Cancha de tenis");
    box("Gimnasio", [15, 5, 10], [50, 2.5, 13], 0x9cad9d, "amenities", "Gimnasio");
    box("Centro de eventos", [18, 6, 12], [-55, 3, -10], 0xc6c7b7, "amenities", "Centro de eventos");
    cylinder("Pileta ornamental", 4, 0.55, [0, 0.15, 17], 0x49a8ad, "landscape", "Pileta ornamental", true);
    for (let tree = 0; tree < 12; tree++) {
      const x = -70 + (tree % 6) * 28, z = tree < 6 ? -44 : 48;
      cylinder(`Árbol del parque ${tree + 1}`, 0.32, 3.5, [x, 1.7, z], 0x765d46, "landscape", "Arbolado");
      cylinder(`Copa del árbol ${tree + 1}`, 1.55, 2.5, [x, 4.5, z], 0x61915d, "landscape", "Arbolado");
    }

    box("Subestación eléctrica", [12, 5.2, 9], [60, 2.6, -15], 0xc4cdc5, "utilities", "Subestación eléctrica", true);
    for (let tx = 0; tx < 2; tx++) {
      box(`Transformador ${tx + 1}`, [3.3, 3.1, 2.6], [57 + tx * 6, 1.8, -14], 0xe4bd47, "utilities", "Transformador", true);
    }
    for (let cell = 0; cell < 6; cell++) {
      box(`Celda media tensión ${cell + 1}`, [1.8, 2.6, 1.25], [55 + cell * 2.4, 1.5, -23], 0xe5bd4a, "utilities", "Celdas de media tensión", true);
    }
    box("Planta de emergencia", [11, 5, 8], [68, 2.5, -31], 0xc4cdc5, "utilities", "Generadores", true);
    for (let generator = 0; generator < 2; generator++) {
      box(`Generador de emergencia ${generator + 1}`, [4.1, 2.2, 2.5], [65 + generator * 5, 1.5, -30], 0x718a83, "utilities", "Generadores", true);
    }
    box("Tablero de transferencia ATS", [2, 2.5, 0.7], [62, 1.3, -30], 0xe5bd4a, "utilities", "Transferencia automática", true);
    box("UPS y banco de baterías", [4, 2.2, 1.5], [73, 1.1, -22], 0xe5bd4a, "utilities", "UPS y baterías", true);

    box("Estación central de regulación de gas", [12, 0.3, 9], [-65, 0.15, 13], 0x8f8e6d, "utilities", "Central de gas", true);
    for (let tank = 0; tank < 2; tank++) {
      cylinder(`Tanque estacionario de gas ${tank + 1}`, 1.35, 4.2, [-68 + tank * 6, 2.35, 16], 0xd5b94c, "utilities", "Almacenamiento de gas", true);
    }
    box("Sala de máquinas y bombeo", [12, 5, 9], [67, 2.5, -10], 0xc1cbc3, "utilities", "Centro de máquinas", true);
    for (let pump = 0; pump < 3; pump++) {
      cylinder(`Bomba principal ${pump + 1}`, 0.9, 1.8, [63 + pump * 3.6, 1.3, -9], 0x44a5b4, "utilities", "Bombeo de agua", true);
    }
    box("Planta de tratamiento de agua", [9, 4, 7], [58, 2, -34], 0x87a9a0, "utilities", "Tratamiento de agua", true);
    for (let well = 0; well < 2; well++) {
      cylinder(`Pozo profundo ${well + 1}`, 0.9, 3.6, [-69 + well * 7, 1.8, 34], 0x5b9eaa, "utilities", "Pozo profundo", true);
    }
    for (let hydrant = 0; hydrant < 6; hydrant++) {
      cylinder(`Hidrante contra incendios ${hydrant + 1}`, 0.36, 1.3, [-68 + hydrant * 26, 0.65, -50], 0xc65347, "utilities", "Hidrantes exteriores", true);
    }
    for (const [x, z] of [[-70, -68], [-25, -68], [25, -68], [70, -68], [-87, -30], [-87, 30], [87, -30], [87, 30], [-70, 68], [0, 68], [70, 68]] as const) {
      cylinder("Poste de distribución eléctrica", 0.24, 9, [x, 4.5, z], 0x848e88, "utilities", "Poste eléctrico", true);
      box("Cruceta de poste", [4.3, 0.18, 0.18], [x, 8.5, z], 0xd2b449, "utilities", "Poste eléctrico", true);
    }

    const sourceCars = source.root.children.filter((object) => object.userData.roadRoute === "perimetral");
    sourceCars.forEach((car, index) => {
      const target = new THREE.Group();
      target.name = `Vehículo 3D DEMO ${index + 1}`;
      const color = [0x347da1, 0xd7d9d4, 0xd79c49, 0x447256, 0xb85c4e][index % 5];
      const body = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.82, 4.7), material(color));
      body.position.y = 0.65;
      target.add(body);
      const cabin = new THREE.Mesh(new THREE.BoxGeometry(2.05, 0.72, 2.2), material(0x31464b));
      cabin.position.set(0, 1.35, -0.15);
      target.add(cabin);
      target.userData.demoZone = "road";
      target.userData.demoCategory = "Vehículo simulado";
      target.userData.demoLabel = target.name;
      root.add(target);
      this.fallbackActors.push({ source: car, target });
    });

    return root;
  }

  private syncSvgActors() {
    for (const { source, target } of this.fallbackActors) {
      target.position.copy(source.position);
      target.quaternion.copy(source.quaternion);
      target.scale.copy(source.scale);
    }
  }

  clear() {
    if (this.interior) this.exitInteriorView();
    if (this.group) { this.scene.remove(this.group); this.group.traverse((o: any) => { o.geometry?.dispose(); o.material?.dispose?.(); }); }
    if (this.fallbackDemoGroup) {
      this.scene.remove(this.fallbackDemoGroup);
      this.fallbackDemoGroup.traverse((object) => { if (object instanceof THREE.Mesh) object.geometry.dispose(); });
      this.fallbackMaterials.forEach((material) => material.dispose());
    }
    this.fallbackDemoGroup = null; this.fallbackMaterials.clear(); this.fallbackActors = [];
    this.group = null; this.communityDemo = null; this.byGlobal.clear(); this.byExpress.clear(); this.selected = []; this.mepSummary = summarizeMepLayers({ systems: [], components: [], connections: [] }); this.rebuildOutlines(); this.dirty = true;
  }
  load(r: IfcLoadResult) {
    this.clear(); const g = new THREE.Group(), sources = new Map<number, { identity: EquipmentIdentity; meshes: THREE.Mesh[] }>();
    for (const m of r.meshes) {
      const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(m.positions, 3)); geo.setAttribute("normal", new THREE.BufferAttribute(m.normals, 3)); geo.setIndex(new THREE.BufferAttribute(m.indices, 1));
      const sourceColor = new THREE.Color(m.color[0], m.color[1], m.color[2]);
      const mat = new THREE.MeshStandardMaterial({ color: ifcFacadeColor(m.ifcType, sourceColor, this.facadeColor), transparent: m.color[3] < 1, opacity: m.color[3], side: THREE.DoubleSide, metalness: 0.08, roughness: 0.68 });
      const mesh = new THREE.Mesh(geo, mat); mesh.matrixAutoUpdate = false; mesh.matrix.fromArray(m.matrix);
      mesh.userData = { globalId: m.globalId, name: m.name, ifcType: m.ifcType, predefinedType: m.predefinedType, expressID: m.expressID, base: mat.color.getHex(), baseOpacity: m.color[3], tint: null as number | null };
      g.add(mesh); (this.byExpress.get(m.expressID) ?? this.byExpress.set(m.expressID, []).get(m.expressID)!).push(mesh);
      if (m.globalId) (this.byGlobal.get(m.globalId) ?? this.byGlobal.set(m.globalId, []).get(m.globalId)!).push(mesh);
      const source = sources.get(m.expressID) ?? { identity: { globalId: m.globalId, expressID: m.expressID, name: m.name, ifcType: m.ifcType }, meshes: [] };
      source.meshes.push(mesh); sources.set(m.expressID, source);
    }
    g.updateMatrixWorld(true);
    for (const { identity, meshes } of sources.values()) {
      const bounds = new THREE.Box3(); meshes.forEach((mesh) => bounds.expandByObject(mesh));
      const parts = createEquipmentProxyMeshes(identity, bounds);
      if (!parts.length) continue;
      meshes.forEach((mesh) => { mesh.userData.visualSource = true; mesh.visible = false; });
      for (const part of parts) {
        const material = part.material as THREE.MeshStandardMaterial;
        part.userData = { ...identity, base: material.color.getHex(), baseOpacity: 1, tint: null as number | null, visualProxy: true };
        g.add(part); (this.byExpress.get(identity.expressID) ?? []).push(part);
        if (identity.globalId) (this.byGlobal.get(identity.globalId) ?? []).push(part);
      }
    }
    this.mepSummary = summarizeMepLayers(r.mep);
    for (const component of r.mep.components) {
      if (component.discipline === "unknown" || component.systemExpressIDs.length === 0) continue;
      const layer = component.discipline;
      for (const mesh of this.byExpress.get(component.expressID) ?? []) {
        const material = mesh.material as THREE.MeshStandardMaterial;
        material.color.setHex(MEP_LAYER_COLORS[layer]); mesh.userData.base = MEP_LAYER_COLORS[layer]; mesh.userData.mepLayer = layer;
        material.needsUpdate = true;
      }
    }
    this.group = g; this.scene.add(g); g.updateMatrixWorld(true); this.bounds.setFromObject(g);
    const c = this.bounds.getCenter(new THREE.Vector3()), s = this.bounds.getSize(new THREE.Vector3()).length() || 10;
    this.homeTarget.copy(c); this.homePos.copy(c).add(new THREE.Vector3(s * 0.95, s * 0.62, s * 0.95)); this.cam.far = s * 30; this.cam.updateProjectionMatrix(); this.home();
    this.apply();
  }
  loadCommunityDemo() {
    this.clear();
    const demo = createCommunityDemo();
    this.group = demo.root;
    this.communityDemo = demo;
    demo.root.updateMatrixWorld(true);
    if (this.fallbackRenderer) {
      this.fallbackDemoGroup = this.createSvgDemo(demo);
      this.scene.add(this.fallbackDemoGroup);
      this.bounds.setFromObject(this.fallbackDemoGroup);
    } else {
      this.scene.add(demo.root);
      this.bounds.setFromObject(demo.root);
    }
    const center = this.bounds.getCenter(new THREE.Vector3()), size = this.bounds.getSize(new THREE.Vector3()).length();
    this.homeTarget.copy(center);
    this.homePos.copy(center).add(new THREE.Vector3(size * 0.88, size * 0.58, size * 0.88));
    this.cam.far = size * 12;
    this.cam.updateProjectionMatrix();
    this.focusDemo("site");
  }
  focusDemo(zone: string) {
    if (!this.group) return;
    this.demoViewZone = zone;
    const meshes: THREE.Mesh[] = [];
    const utilityCategories = /tablero|canalización|celda|transformador|generador|gas|incendio|rociador|bombeo|pozo|hidráulica|máquinas|ascensor|ups|eléctric|poste|combustible|regulación|ventilación|intercomunicador|acceso|hidrante|presurización|tratamiento|alarma|protección contra rayos/i;
    this.group.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      const mesh = object as THREE.Mesh;
      const meshZone = String(mesh.userData.demoZone ?? "");
      const isUtilitySystem = utilityCategories.test(String(mesh.userData.demoCategory ?? ""));
      const visible = zone === "site"
        || zone === "basements" && meshZone.startsWith("basement-")
        || zone.startsWith("basement-") && meshZone === zone
        || zone.startsWith("tower-") && (meshZone === zone || ["surface", "road", "landscape", "amenities", "security"].includes(meshZone))
        || ["amenities", "landscape", "security"].includes(zone) && (meshZone === zone || meshZone === "surface")
        || zone === "utilities" && (meshZone === "utilities" || meshZone === "surface" || isUtilitySystem);
      mesh.userData.demoHidden = !visible;
      mesh.visible = visible;
      if (visible && (zone === "site" || zone === "basements" && meshZone.startsWith("basement-") || meshZone === zone || zone === "utilities" && isUtilitySystem)) meshes.push(mesh);
    });
    const fallbackMeshes: THREE.Mesh[] = [];
    this.fallbackDemoGroup?.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      const meshZone = String(object.userData.demoZone ?? "");
      const category = String(object.userData.demoCategory ?? "");
      const isUtilitySystem = Boolean(object.userData.demoUtility) || utilityCategories.test(category);
      const visible = zone === "site"
        || zone === "basements" && meshZone.startsWith("basement-")
        || zone.startsWith("basement-") && meshZone === zone
        || zone.startsWith("tower-") && (meshZone === zone || ["surface", "road", "landscape", "amenities", "security"].includes(meshZone))
        || ["amenities", "landscape", "security"].includes(zone) && (meshZone === zone || meshZone === "surface")
        || zone === "utilities" && (meshZone === "utilities" || meshZone === "surface" || isUtilitySystem);
      object.visible = visible;
      if (visible && (zone === "site" || zone === "basements" && meshZone.startsWith("basement-") || meshZone === zone || zone === "utilities" && isUtilitySystem)) fallbackMeshes.push(object);
    });
    const box = new THREE.Box3();
    (this.fallbackDemoGroup ? fallbackMeshes : meshes).forEach((mesh) => box.expandByObject(mesh));
    if (!box.isEmpty()) {
      const size = box.getSize(new THREE.Vector3()).length();
      const center = box.getCenter(new THREE.Vector3());
      const direction = this.homePos.clone().sub(this.homeTarget).normalize();
      this.controls.target.copy(center);
      const framing = zone === "site" ? 1.05 : zone.startsWith("tower-") ? 1.75 : zone === "utilities" ? 1.15 : 1.3;
      this.cam.position.copy(center).add(direction.multiplyScalar(Math.max(size * framing, 32)));
      this.cam.far = Math.max(size * 8, 500);
      this.cam.updateProjectionMatrix();
      this.controls.update();
      this.homeTarget.copy(center);
      this.homePos.copy(this.cam.position);
    }
    this.apply();
  }
  home() { if (this.communityDemo) return this.focusDemo("site"); this.controls.target.copy(this.homeTarget); this.cam.position.copy(this.homePos); this.controls.update(); this.dirty = true; }
  get interiorActive() { return this.interior !== null; }
  get interiorCornerIndex() { return this.interior?.index ?? -1; }
  get interiorCornerCount() { return this.interior?.views.length ?? 0; }
  interiorViewCount(meshes: THREE.Mesh[]) { return this.renderer ? interiorCameraViews(meshes).length : 0; }
  enterInteriorView(meshes: THREE.Mesh[]) {
    if (!this.renderer || this.interior) return this.interiorCornerCount;
    const space = meshes.find((mesh) => String(mesh.userData.ifcType ?? "").toUpperCase() === "IFCSPACE");
    if (!space || !Number.isFinite(space.userData.expressID)) return 0;
    const spaceMeshes = meshes.filter((mesh) => mesh.userData.expressID === space.userData.expressID && String(mesh.userData.ifcType ?? "").toUpperCase() === "IFCSPACE");
    const views = interiorCameraViews(spaceMeshes);
    if (views.length < 2) return 0;
    this.interior = {
      spaceExpressID: space.userData.expressID,
      views,
      index: 0,
      savedPosition: this.cam.position.clone(),
      savedTarget: this.controls.target.clone(),
      savedFov: this.cam.fov,
      controlsEnabled: this.controls.enabled,
      yaw: 0,
      pitch: 0,
    };
    this.controls.enabled = false;
    this.cam.fov = 75;
    this.host.classList.add("interior-mode");
    this.setInteriorCorner(0);
    this.apply(); this.rebuildOutlines();
    return views.length;
  }
  setInteriorCorner(index: number) {
    if (!this.interior) return;
    const count = this.interior.views.length;
    this.interior.index = ((index % count) + count) % count;
    const view = this.interior.views[this.interior.index];
    const direction = view.target.clone().sub(view.position).normalize();
    this.interior.yaw = Math.atan2(direction.x, direction.z);
    this.interior.pitch = Math.asin(THREE.MathUtils.clamp(direction.y, -1, 1));
    this.cam.position.copy(view.position);
    this.updateInteriorDirection();
  }
  exitInteriorView() {
    if (!this.interior) return;
    const state = this.interior;
    this.interior = null; this.interiorPointer = null;
    this.controls.enabled = state.controlsEnabled;
    this.controls.target.copy(state.savedTarget);
    this.cam.position.copy(state.savedPosition);
    this.cam.fov = state.savedFov;
    this.cam.updateProjectionMatrix();
    this.controls.update();
    this.host.classList.remove("interior-mode");
    this.apply(); this.rebuildOutlines();
  }
  private updateInteriorDirection() {
    if (!this.interior) return;
    const { yaw, pitch } = this.interior;
    const direction = new THREE.Vector3(Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch));
    this.cam.lookAt(this.cam.position.clone().add(direction));
    this.dirty = true;
  }
  fit(meshes: THREE.Mesh[]) {
    if (!meshes.length) return this.home(); const box = new THREE.Box3(); meshes.forEach((m) => box.expandByObject(m)); if (box.isEmpty()) return;
    const pose = fitCameraPose(this.cam.position, this.controls.target, box); this.controls.target.copy(pose.target);
    this.cam.position.copy(pose.position); this.controls.update(); this.dirty = true;
  }
  meshesOf(expressIDs: Iterable<number>): THREE.Mesh[] { const out: THREE.Mesh[] = []; for (const id of expressIDs) out.push(...(this.byExpress.get(id) ?? [])); return out; }
  setMepLayerVisible(layer: MepLayer, visible: boolean) { this.mepVisibility[layer] = visible; this.apply(); }
  isMepLayerVisible(layer: MepLayer) { return this.mepVisibility[layer]; }
  getMepSummary() { return this.mepSummary; }
  setFacadeColor(hex: number) { this.facadeColor = hex; this.apply(); }

  /** Mallas del modelo en coordenadas de mundo, con sus colores reales (sin rayos X ni selección). */
  exportMeshes(): ExportMesh[] {
    const out: ExportMesh[] = [];
    this.group?.updateMatrixWorld(true);
    this.group?.traverse((object) => {
      if (!(object instanceof THREE.Mesh) || object.userData.visualSource) return;
      const position = object.geometry.getAttribute("position"), u = object.userData;
      if (!position) return;
      const positions = new Float32Array(position.count * 3), point = new THREE.Vector3();
      for (let i = 0; i < position.count; i++) point.fromBufferAttribute(position, i).applyMatrix4(object.matrixWorld).toArray(positions, i * 3);
      const ifcType = String(u.ifcType ?? "IFC");
      // getHex está en sRGB, el mismo espacio que espera el HTML exportado.
      const hex = new THREE.Color(/^ifcwall/i.test(ifcType) ? this.facadeColor : u.base).getHex();
      out.push({
        ifcType,
        positions,
        indices: object.geometry.index ? object.geometry.index.array : Array.from({ length: position.count }, (_, i) => i),
        color: [(hex >> 16) / 255, ((hex >> 8) & 255) / 255, (hex & 255) / 255, u.baseOpacity ?? 1],
      });
    });
    return out;
  }

  // ---------- selección y estados visuales ----------
  private outlines: THREE.LineSegments[] = [];
  /** Contorno blanco sobre la selección (visible a través de las capas de rayos X) + resalte emisivo del color de salud. */
  private rebuildOutlines() {
    for (const o of this.outlines) { this.scene.remove(o); o.geometry.dispose(); (o.material as THREE.Material).dispose(); } this.outlines = [];
    for (const m of this.selected.filter((mesh) => !mesh.userData.visualSource && !mesh.userData.visualProxy && !(this.interior?.spaceExpressID === mesh.userData.expressID)).slice(0, 60)) { const l = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 25), new THREE.LineBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 0.95 })); l.matrixAutoUpdate = false; l.matrix.copy(m.matrix); l.renderOrder = 20; this.scene.add(l); this.outlines.push(l); }
    this.dirty = true;
  }
  setSelection(ms: THREE.Mesh[]) { this.selected = ms; this.apply(); this.rebuildOutlines(); }
  /** Tinta por salud del gemelo (hex) o restaura el color original (null). */
  tint(globalId: string, hex: number | null) { (this.byGlobal.get(globalId) ?? []).forEach((m) => (m.userData.tint = hex)); this.apply(); }
  clearTints() { this.group?.children.forEach((m) => (m.userData.tint = null)); this.apply(); }
  setWireframe(b: boolean) { this.wire = b; this.apply(); } setXray(b: boolean) { this.xray = b; this.apply(); } setIsolate(b: boolean) { this.isolate = b; this.apply(); }
  /** frac 0..1 sobre la altura del modelo; null desactiva el corte. */
  setSection(frac: number | null) { this.section = frac; if (frac != null) this.clip.constant = this.bounds.min.y + (this.bounds.max.y - this.bounds.min.y) * frac + 0.001; this.apply(); }
  private apply() {
    const sel = new Set(this.selected);
    this.group?.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return;
      const m = o as THREE.Mesh, mat = m.material as THREE.MeshStandardMaterial, u = m.userData, isSel = sel.has(m);
      const isWall = /^ifcwall/i.test(String(u.ifcType ?? ""));
      mat.color.setHex(u.tint ?? (isWall ? this.facadeColor : u.base)); mat.emissive.setHex(isSel ? (u.tint ?? 0x2b4f8f) : 0x000000); mat.emissiveIntensity = isSel ? 0.5 : 1; mat.wireframe = this.wire; mat.clippingPlanes = this.section != null ? [this.clip] : [];
      const preview = ifcMaterialPreview(
        String(u.ifcType ?? ""),
        u.baseOpacity,
        this.xray,
        isSel,
        String(u.predefinedType ?? ""),
      );
      const hiddenMepLayer = u.mepLayer && !this.mepVisibility[u.mepLayer as MepLayer];
      const hiddenInteriorSpace = this.interior?.spaceExpressID === u.expressID && String(u.ifcType).toUpperCase() === "IFCSPACE";
      mat.transparent = preview.transparent; mat.opacity = preview.opacity; mat.depthWrite = preview.depthWrite; m.renderOrder = preview.renderOrder; m.visible = !u.demoHidden && !u.visualSource && !hiddenMepLayer && !hiddenInteriorSpace && !(this.isolate && sel.size > 0 && !isSel); mat.needsUpdate = true;
    });
    this.dirty = true;
  }

  // ---------- picking y proyección ----------
  pickAt(clientX: number, clientY: number): PickInfo | null {
    if (!this.group) return null; const b = this.canvas.getBoundingClientRect(); const ndc = new THREE.Vector2(((clientX - b.left) / b.width) * 2 - 1, -((clientY - b.top) / b.height) * 2 + 1);
    this.ray.setFromCamera(ndc, this.cam);
    // en rayos X el clic atraviesa muros y losas translúcidos; un plano de corte activo descarta lo recortado
    const hit = this.ray.intersectObjects(this.group.children, true).find((h) => h.object.visible && !(this.xray && SHELL.includes(String(h.object.userData.ifcType).toLowerCase()) && !this.selected.includes(h.object as THREE.Mesh)) && (this.section == null || this.clip.distanceToPoint(h.point) >= -1e-6));   // ignora lo recortado por el plano de corte
    if (!hit) return null; const m = hit.object as THREE.Mesh, u = m.userData; return { mesh: m, globalId: u.globalId, expressID: u.expressID, name: u.name, ifcType: u.ifcType };
  }
  /** Centro del conjunto de mallas en píxeles CSS relativos al contenedor. */
  project(ms: THREE.Mesh[]): { x: number; y: number } | null {
    if (!ms.length) return null; const box = new THREE.Box3(); ms.forEach((m) => box.expandByObject(m)); box.getCenter(this.v); this.v.y = box.max.y; this.v.project(this.cam);
    if (this.v.z > 1) return null; return { x: (this.v.x * 0.5 + 0.5) * this.host.clientWidth, y: (-this.v.y * 0.5 + 0.5) * this.host.clientHeight };
  }
  /** Rango de altura del modelo (para el control de corte). */
  heightRange(): [number, number] { return [this.bounds.min.y, this.bounds.max.y]; }
  stats() { let meshes = 0, visible = 0; this.group?.traverse((object) => { if (object instanceof THREE.Mesh) { meshes++; if (object.visible) visible++; } }); return { meshes, frames: this.frames, selected: this.selected.length, wire: this.wire, xray: this.xray, isolate: this.isolate, section: this.section, visible }; }
}
