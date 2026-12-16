import * as THREE from "three";

export const COMMUNITY_DEMO = {
  buildings: 3,
  floorsPerBuilding: 14,
  apartmentsPerFloor: 4,
  basementLevels: 3,
  parkingSpacesPerBasement: 100,
  simulatedPeople: 18,
  simulatedVehicles: 9,
  cameraFeeds: 8,
  simulatedSensors: 42,
} as const;

export const COMMUNITY_DEMO_ZONES = [
  { id: "site", label: "Conjunto completo" },
  { id: "basements", label: "Sótanos B1–B3" },
  { id: "basement-1", label: "Sótano B1 · 100 plazas" },
  { id: "basement-2", label: "Sótano B2 · 100 plazas" },
  { id: "basement-3", label: "Sótano B3 · 100 plazas" },
  { id: "tower-a", label: "Edificio A · 14 pisos" },
  { id: "tower-b", label: "Edificio B · 14 pisos" },
  { id: "tower-c", label: "Edificio C · 14 pisos" },
  { id: "amenities", label: "Amenidades y recreación" },
  { id: "landscape", label: "Parque y jardines" },
  { id: "security", label: "Caseta de vigilancia" },
  { id: "utilities", label: "Cuartos técnicos e infraestructura" },
] as const;

type Zone = (typeof COMMUNITY_DEMO_ZONES)[number]["id"] | "surface" | "landscape" | "road" | "amenities" | "security";
type Landmark = { id: string; label: string; zone: Zone; category: string };

export const COMMUNITY_DEMO_LANDMARKS: Landmark[] = [
  { id: "tower-a", label: "Edificio A · 14 pisos · 56 departamentos", zone: "tower-a", category: "Edificio A" },
  { id: "tower-b", label: "Edificio B · 14 pisos · 56 departamentos", zone: "tower-b", category: "Edificio B" },
  { id: "tower-c", label: "Edificio C · 14 pisos · 56 departamentos", zone: "tower-c", category: "Edificio C" },
  { id: "basements", label: "Sótanos B1–B3 · 300 estacionamientos", zone: "basements", category: "Estacionamiento" },
  { id: "basement-1", label: "Sótano B1 · 100 estacionamientos", zone: "basement-1", category: "Sótano B1" },
  { id: "basement-2", label: "Sótano B2 · 100 estacionamientos", zone: "basement-2", category: "Sótano B2" },
  { id: "basement-3", label: "Sótano B3 · 100 estacionamientos", zone: "basement-3", category: "Sótano B3" },
  { id: "pool", label: "Piscina y solárium", zone: "amenities", category: "Piscina" },
  { id: "sports", label: "Cancha sintética y tenis", zone: "amenities", category: "Cancha" },
  { id: "gym", label: "Gimnasio", zone: "amenities", category: "Gimnasio" },
  { id: "events", label: "Centro de eventos", zone: "amenities", category: "Centro de eventos" },
  { id: "playground", label: "Juegos infantiles", zone: "amenities", category: "Juegos infantiles" },
  { id: "park", label: "Parque, pileta y jardines", zone: "landscape", category: "Pileta ornamental" },
  { id: "security", label: "Caseta y centro de vigilancia DEMO", zone: "security", category: "Caseta de vigilancia" },
  { id: "utilities", label: "Subestación, planta eléctrica, gas, bombeo y cuartos técnicos", zone: "utilities", category: "Tablero eléctrico" },
];

export interface CommunityDemoScene {
  root: THREE.Group;
  update(now: number): void;
}

export function createCommunityDemo(): CommunityDemoScene {
  const root = new THREE.Group();
  root.name = "Conjunto residencial DEMO · escena sintética";
  const materials = {
    grass: new THREE.MeshStandardMaterial({ color: 0x52855b, roughness: 0.94 }),
    grassLight: new THREE.MeshStandardMaterial({ color: 0x77a76c, roughness: 0.9 }),
    concrete: new THREE.MeshStandardMaterial({ color: 0xb9c2ba, roughness: 0.82 }),
    road: new THREE.MeshStandardMaterial({ color: 0x343d3d, roughness: 0.9 }),
    roadMark: new THREE.MeshStandardMaterial({ color: 0xe7dca8, roughness: 0.8 }),
    structure: new THREE.MeshStandardMaterial({ color: 0x89958e, roughness: 0.76, metalness: 0.12 }),
    solar: new THREE.MeshStandardMaterial({ color: 0x183a54, roughness: 0.3, metalness: 0.5 }),
    greenRoof: new THREE.MeshStandardMaterial({ color: 0x55865a, roughness: 0.92 }),
    rainwater: new THREE.MeshStandardMaterial({ color: 0x439bb0, roughness: 0.25, metalness: 0.12 }),
    metal: new THREE.MeshStandardMaterial({ color: 0x899496, roughness: 0.42, metalness: 0.68 }),
    electrical: new THREE.MeshStandardMaterial({ color: 0xe7bd43, roughness: 0.46, metalness: 0.3 }),
    cable: new THREE.MeshStandardMaterial({ color: 0x303a43, roughness: 0.66, metalness: 0.18 }),
    gas: new THREE.MeshStandardMaterial({ color: 0xd7b749, roughness: 0.45, metalness: 0.25 }),
    safety: new THREE.MeshStandardMaterial({ color: 0xc74a3d, roughness: 0.58, metalness: 0.16 }),
    equipment: new THREE.MeshStandardMaterial({ color: 0x738b88, roughness: 0.53, metalness: 0.32 }),
    tower: new THREE.MeshStandardMaterial({ color: 0xd7d8ca, roughness: 0.76 }),
    slab: new THREE.MeshStandardMaterial({ color: 0x9ca9a2, roughness: 0.84 }),
    glass: new THREE.MeshPhysicalMaterial({ color: 0x7fa6b0, roughness: 0.13, metalness: 0.42, clearcoat: 0.85, clearcoatRoughness: 0.08, transparent: true, opacity: 0.88 }),
    balcony: new THREE.MeshStandardMaterial({ color: 0x9bb7ae, roughness: 0.38, metalness: 0.28, transparent: true, opacity: 0.72 }),
    roof: new THREE.MeshStandardMaterial({ color: 0x596760, roughness: 0.78 }),
    water: new THREE.MeshPhysicalMaterial({ color: 0x35aabd, roughness: 0.08, metalness: 0.08, clearcoat: 0.9, clearcoatRoughness: 0.04, transparent: true, opacity: 0.9 }),
    sport: new THREE.MeshStandardMaterial({ color: 0x22774f, roughness: 0.9 }),
    sportAlt: new THREE.MeshStandardMaterial({ color: 0x308764, roughness: 0.9 }),
    flowers: [0xf08b9e, 0xf0cd62, 0xa999df, 0xf5f0d7].map((color) => new THREE.MeshStandardMaterial({ color, roughness: 0.8 })),
    tree: new THREE.MeshStandardMaterial({ color: 0x69513d, roughness: 0.9 }),
    leaves: [0x377c4d, 0x438b55, 0x569657].map((color) => new THREE.MeshStandardMaterial({ color, roughness: 0.88 })),
    garage: new THREE.MeshStandardMaterial({ color: 0x6a7775, roughness: 0.87 }),
    parkingLine: new THREE.MeshStandardMaterial({ color: 0xe5e5cd, roughness: 0.85 }),
    vehicle: [0x347da1, 0xd7d9d4, 0xd79c49, 0x447256, 0xb85c4e].map((color) => new THREE.MeshStandardMaterial({ color, roughness: 0.42, metalness: 0.22 })),
    vehicleGlass: new THREE.MeshStandardMaterial({ color: 0x273b43, roughness: 0.2, metalness: 0.28 }),
    tire: new THREE.MeshStandardMaterial({ color: 0x232728, roughness: 0.94 }),
    skin: new THREE.MeshStandardMaterial({ color: 0xd1a07e, roughness: 0.85 }),
    clothes: [0x4ea78b, 0x6190c1, 0xe4aa51, 0xb67caa, 0xe1e7de].map((color) => new THREE.MeshStandardMaterial({ color, roughness: 0.82 })),
    fountain: new THREE.MeshStandardMaterial({ color: 0xaab5ad, roughness: 0.42 }),
    light: new THREE.MeshStandardMaterial({ color: 0xffe6a1, emissive: 0x9a662b, emissiveIntensity: 0.4 }),
    facility: new THREE.MeshStandardMaterial({ color: 0xd0d5ca, roughness: 0.72 }),
    sensor: new THREE.MeshStandardMaterial({ color: 0x5be2a5, emissive: 0x18a76c, emissiveIntensity: 0.8, roughness: 0.3 }),
  };
  const vehicleRoute = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-75, 0.18, -62),
    new THREE.Vector3(0, 0.18, -62),
    new THREE.Vector3(75, 0.18, -62),
    new THREE.Vector3(79, 0.18, -58),
    new THREE.Vector3(79, 0.18, 0),
    new THREE.Vector3(79, 0.18, 58),
    new THREE.Vector3(75, 0.18, 62),
    new THREE.Vector3(0, 0.18, 62),
    new THREE.Vector3(-75, 0.18, 62),
    new THREE.Vector3(-79, 0.18, 58),
    new THREE.Vector3(-79, 0.18, 0),
    new THREE.Vector3(-79, 0.18, -58),
  ], true, "catmullrom", 0.2);
  vehicleRoute.arcLengthDivisions = 300;
  const vehicleRouteLength = vehicleRoute.getLength();
  const shadowCasters = new Set(["Edificio", "Estructura", "Arbolado", "Jardinería vertical"]);
  const shadowReceivers = new Set(["Área común", "Edificio", "Estructura", "Fachada", "Piso residencial", "Vía vehicular", "Sendero peatonal"]);
  let nextId = -1;
  const addMesh = (geometry: THREE.BufferGeometry, material: THREE.Material, position: THREE.Vector3, zone: Zone, label: string, category = "Instalación DEMO") => {
    const meshMaterial = material.clone();
    const mesh = new THREE.Mesh(geometry, meshMaterial);
    mesh.position.copy(position);
    mesh.castShadow = shadowCasters.has(category);
    mesh.receiveShadow = shadowReceivers.has(category);
    mesh.userData = { demo: true, demoId: nextId--, demoZone: zone, demoLabel: label, demoCategory: category, ifcType: category, name: label, expressID: nextId, globalId: null, base: (meshMaterial as THREE.MeshStandardMaterial).color?.getHex() ?? 0xffffff, baseOpacity: (meshMaterial as THREE.MeshStandardMaterial).opacity ?? 1, tint: null };
    root.add(mesh);
    return mesh;
  };
  const box = (label: string, dims: [number, number, number], pos: [number, number, number], mat: THREE.Material, zone: Zone, category?: string) =>
    addMesh(new THREE.BoxGeometry(...dims), mat, new THREE.Vector3(...pos), zone, label, category);
  const cylinder = (label: string, radius: number, height: number, pos: [number, number, number], mat: THREE.Material, zone: Zone, category?: string, segments = 16) =>
    addMesh(new THREE.CylinderGeometry(radius, radius, height, segments), mat, new THREE.Vector3(...pos), zone, label, category);
  const pipe = (label: string, start: THREE.Vector3, end: THREE.Vector3, radius: number, mat: THREE.Material, zone: Zone, category: string) => {
    const direction = end.clone().sub(start);
    const mesh = addMesh(
      new THREE.CylinderGeometry(radius, radius, direction.length(), 10),
      mat,
      start.clone().add(end).multiplyScalar(0.5),
      zone,
      label,
      category,
    );
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    return mesh;
  };
  const group = (name: string, zone: Zone) => {
    const object = new THREE.Group();
    object.name = name;
    object.userData = { demo: true, demoZone: zone };
    root.add(object);
    return object;
  };
  const taggedBox = (parent: THREE.Group, label: string, dims: [number, number, number], pos: [number, number, number], mat: THREE.Material, zone: Zone, category: string) => {
    const material = mat.clone();
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(...dims), material);
    mesh.position.set(...pos);
    mesh.castShadow = shadowCasters.has(category);
    mesh.receiveShadow = shadowReceivers.has(category);
    mesh.userData = { demo: true, demoId: nextId--, demoZone: zone, demoLabel: label, demoCategory: category, ifcType: category, name: label, expressID: nextId, globalId: null, base: (material as THREE.MeshStandardMaterial).color?.getHex() ?? 0xffffff, baseOpacity: (material as THREE.MeshStandardMaterial).opacity ?? 1, tint: null };
    parent.add(mesh);
    return mesh;
  };

  box("Jardines y terreno del conjunto", [184, 0.5, 144], [0, -0.34, 0], materials.grass, "surface", "Área común");
  box("Vía perimetral norte", [166, 0.22, 8], [0, 0.02, -62], materials.road, "road", "Vía vehicular");
  box("Vía perimetral sur", [166, 0.22, 8], [0, 0.02, 62], materials.road, "road", "Vía vehicular");
  box("Vía perimetral oeste", [8, 0.22, 116], [-79, 0.02, 0], materials.road, "road", "Vía vehicular");
  box("Vía perimetral este", [8, 0.22, 116], [79, 0.02, 0], materials.road, "road", "Vía vehicular");
  for (let dash = -5; dash <= 5; dash++) {
    const offset = dash * 13;
    for (const z of [-62, 62]) box("Demarcación central de vía", [6, 0.035, 0.16], [offset, 0.15, z], materials.roadMark, "road", "Demarcación vial");
    for (const x of [-79, 79]) box("Demarcación central de vía", [0.16, 0.035, 6], [x, 0.15, offset], materials.roadMark, "road", "Demarcación vial");
  }
  for (const [label, x, z, width, depth] of [
    ["Paseo central", 0, 16, 8, 48], ["Paseo transversal", 0, 34, 132, 5],
    ["Alameda norte", 0, -43, 112, 4], ["Acceso principal", 0, -57, 14, 11],
  ] as const) box(label, [width, 0.18, depth], [x, 0.04, z], materials.concrete, "landscape", "Sendero peatonal");
  const animated: { object: THREE.Group; phase: number; kind: "person" | "car" | "elevator"; interactionPair?: number; interactionSide?: number }[] = [];
  for (let i = 0; i < 30; i++) {
    const x = -67 + (i % 10) * 14.8, z = -51 + Math.floor(i / 10) * 48;
    cylinder(`Macetero ajardinado ${i + 1}`, 1.45, 0.35, [x, 0.15, z], materials.grassLight, "landscape", "Jardinería");
    cylinder(`Árbol ornamental ${i + 1}`, 0.3, 3.4, [x, 1.9, z], materials.tree, "landscape", "Arbolado");
    const crown = cylinder(`Copa frondosa ${i + 1}`, 1.45, 2.4, [x, 4.3, z], materials.leaves[i % materials.leaves.length], "landscape", "Arbolado", 12);
    crown.geometry.dispose();
    crown.geometry = new THREE.SphereGeometry(1.35, 10, 8);
    crown.scale.set(1, 1.22, 1);
  }
  for (let bed = 0; bed < 22; bed++) {
    const x = -63 + (bed % 11) * 12.6, z = bed < 11 ? -37 : 48;
    for (let bloom = 0; bloom < 7; bloom++) {
      cylinder(`Jardín floral DEMO ${bed + 1}`, 0.12, 0.18, [x + (bloom % 4) * 0.34 - 0.5, 0.26, z + Math.floor(bloom / 4) * 0.42], materials.flowers[(bed + bloom) % materials.flowers.length], "landscape", "Jardinería", 8);
    }
  }

  const towerPositions: [number, string, Zone][] = [[-38, "A", "tower-a"], [0, "B", "tower-b"], [38, "C", "tower-c"]];
  for (const [x, letter, zone] of towerPositions) {
    const name = `Edificio ${letter}`;
    box(`${name} · plataforma`, [26, 0.75, 25], [x, 0.38, -20], materials.concrete, zone, "Edificio");
    box(`${name} · núcleo de ascensores`, [5, 38.8, 4.5], [x, 19.8, -20], materials.roof, zone, "Ascensores");
    box(`${name} · núcleo vidriado de ascensores`, [1.5, 37, 1.1], [x, 19.8, -17.5], materials.glass, zone, "Ascensores");
    box(`${name} · vestíbulo de acceso`, [8, 3.2, 4], [x, 1.9, -7], materials.facility, zone, "Vestíbulo");
    box(`${name} · puerta principal`, [2.4, 2.6, 0.16], [x, 1.65, -4.95], materials.glass, zone, "Acceso");
    box(`${name} · marquesina de entrada`, [9, 0.28, 2.4], [x, 3.55, -6.1], materials.roof, zone, "Acceso");
    const balconyFoliage = new THREE.InstancedMesh(
      new THREE.SphereGeometry(0.65, 8, 6),
      materials.leaves[towerPositions.findIndex((tower) => tower[1] === letter)].clone(),
      COMMUNITY_DEMO.floorsPerBuilding * COMMUNITY_DEMO.apartmentsPerFloor * 3,
    );
    balconyFoliage.name = `${name} · vegetación en balcones`;
    balconyFoliage.castShadow = true;
    balconyFoliage.receiveShadow = true;
    let foliageIndex = 0;
    const foliageMatrix = new THREE.Matrix4();
    const foliageScale = new THREE.Vector3(0.82, 0.9, 0.66);
    const foliageRotation = new THREE.Quaternion();
    const elevator = group(`${name} · cabina de ascensor DEMO`, zone);
    elevator.position.set(x, 0, -20);
    taggedBox(elevator, `${name} · cabina móvil de ascensor`, [2.4, 2.2, 2.5], [0, 1.1, 0], materials.sensor, zone, "Ascensor DEMO");
    taggedBox(elevator, `${name} · piso de cabina`, [2.4, 0.14, 2.5], [0, 0.08, 0], materials.roof, zone, "Ascensor DEMO");
    animated.push({ object: elevator, phase: towerPositions.findIndex((tower) => tower[1] === letter) * 7.5, kind: "elevator" });
    for (let floor = 0; floor < COMMUNITY_DEMO.floorsPerBuilding; floor++) {
      const y = 1.25 + floor * 2.72;
      box(`${name} · losa piso ${floor + 1}`, [23, 0.3, 22], [x, y, -20], materials.slab, zone, "Piso residencial");
      for (const z of [-9.1, -30.9]) {
        box(`${name} · viga perimetral piso ${floor + 1}`, [23, 0.34, 0.42], [x, y + 0.17, z], materials.structure, zone, "Estructura");
        for (const gridX of [-11, -5.5, 0, 5.5, 11]) {
          box(`${name} · columna estructural piso ${floor + 1}`, [0.42, 2.5, 0.42], [x + gridX, y + 1.42, z], materials.structure, zone, "Estructura");
        }
      }
      for (const sideX of [-11.1, 11.1]) {
        box(`${name} · viga lateral piso ${floor + 1}`, [0.42, 0.34, 22], [x + sideX, y + 0.17, -20], materials.structure, zone, "Estructura");
        for (const gridZ of [-9.1, -20, -30.9]) {
          box(`${name} · columna lateral piso ${floor + 1}`, [0.42, 2.5, 0.42], [x + sideX, y + 1.42, gridZ], materials.structure, zone, "Estructura");
        }
      }
      for (const gridX of [-11, -5.5, 0, 5.5, 11]) {
        box(`${name} · parasol vertical piso ${floor + 1}`, [0.12, 2.2, 0.5], [x + gridX, y + 1.48, -8.78], materials.roof, zone, "Protección solar");
      }
      box(`${name} · antepecho frontal piso ${floor + 1}`, [23, 0.32, 0.24], [x, y + 0.48, -8.96], materials.tower, zone, "Fachada");
      box(`${name} · dintel frontal piso ${floor + 1}`, [23, 0.28, 0.24], [x, y + 2.55, -8.96], materials.tower, zone, "Fachada");
      box(`${name} · antepecho posterior piso ${floor + 1}`, [23, 0.32, 0.24], [x, y + 0.48, -31.04], materials.tower, zone, "Fachada");
      box(`${name} · dintel posterior piso ${floor + 1}`, [23, 0.28, 0.24], [x, y + 2.55, -31.04], materials.tower, zone, "Fachada");
      for (const sideX of [-11.47, 11.47]) {
        box(`${name} · antepecho lateral piso ${floor + 1}`, [0.24, 0.32, 21.7], [x + sideX, y + 0.48, -20], materials.tower, zone, "Fachada");
        box(`${name} · dintel lateral piso ${floor + 1}`, [0.24, 0.28, 21.7], [x + sideX, y + 2.55, -20], materials.tower, zone, "Fachada");
        box(`${name} · ventana lateral piso ${floor + 1}`, [0.16, 1.78, 9.5], [x + sideX, y + 1.53, -25.25], materials.glass, zone, "Departamento");
        box(`${name} · ventana lateral piso ${floor + 1}`, [0.16, 1.78, 9.5], [x + sideX, y + 1.53, -14.75], materials.glass, zone, "Departamento");
        box(`${name} · montante lateral piso ${floor + 1}`, [0.22, 2.2, 0.2], [x + sideX, y + 1.48, -20], materials.roof, zone, "Fachada");
      }
      for (let unit = 0; unit < 4; unit++) {
        const wx = x - 8.6 + unit * 5.72;
        box(`${name} · ventana departamento ${unit + 1} piso ${floor + 1}`, [4.85, 1.78, 0.16], [wx, y + 1.53, -8.91], materials.glass, zone, "Departamento");
        box(`${name} · ventana posterior ${unit + 1} piso ${floor + 1}`, [4.7, 1.72, 0.16], [wx, y + 1.5, -31.08], materials.glass, zone, "Departamento");
        box(`${name} · división de departamento ${unit + 1} piso ${floor + 1}`, [0.12, 2.38, 21.7], [x - 8.6 + (unit + 0.5) * 5.72, y + 1.38, -20], materials.facility, zone, "Tabiquería interior");
        box(`${name} · balcón ${unit + 1} piso ${floor + 1}`, [4.5, 0.12, 1.2], [wx, y + 0.56, -7.9], materials.concrete, zone, "Balcón");
        box(`${name} · baranda ${unit + 1} piso ${floor + 1}`, [4.5, 0.82, 0.12], [wx, y + 1.0, -7.34], materials.balcony, zone, "Balcón");
        box(`${name} · jardinera de balcón ${unit + 1} piso ${floor + 1}`, [4.1, 0.36, 0.48], [wx, y + 0.8, -7.72], materials.greenRoof, zone, "Jardinería vertical");
        for (const leafOffset of [-1.25, 0, 1.25]) {
          foliageMatrix.compose(
            new THREE.Vector3(wx + leafOffset, y + 1.18, -7.72),
            foliageRotation,
            foliageScale,
          );
          balconyFoliage.setMatrixAt(foliageIndex++, foliageMatrix);
        }
        const partitionZ = -23.8;
        box(`${name} · tabique dormitorio piso ${floor + 1}`, [1.95, 2.35, 0.12], [wx - 1.45, y + 1.35, partitionZ], materials.facility, zone, "Tabiquería interior");
        box(`${name} · tabique dormitorio piso ${floor + 1}`, [1.95, 2.35, 0.12], [wx + 1.45, y + 1.35, partitionZ], materials.facility, zone, "Tabiquería interior");
        box(`${name} · dintel de puerta interior piso ${floor + 1}`, [0.95, 0.32, 0.12], [wx, y + 2.35, partitionZ], materials.facility, zone, "Puerta interior");
      }
      for (const sideZ of [-25.2, -14.8]) for (let win = 0; win < 2; win++) {
        box(`${name} · ventana lateral piso ${floor + 1}`, [0.18, 1.55, 3.8], [x + (win ? 11.55 : -11.55), y + 1.42, sideZ], materials.glass, zone, "Departamento");
      }
      box(`${name} · núcleo protegido de escalera piso ${floor + 1}`, [3.8, 2.45, 4], [x - 4.2, y + 1.38, -20], materials.facility, zone, "Escalera");
      box(`${name} · puerta de ascensor piso ${floor + 1}`, [2.2, 2.3, 0.12], [x, y + 1.45, -17.2], materials.structure, zone, "Puertas de ascensor");
      for (let step = 0; step < 8; step++) {
        box(`${name} · peldaño tramo inferior ${step + 1} piso ${floor + 1}`, [1.35, 0.16, 0.48], [x - 4.2, y + 0.32 + step * 0.15, -21.4 + step * 0.58], materials.structure, zone, "Escalera");
        box(`${name} · peldaño tramo superior ${step + 1} piso ${floor + 1}`, [1.35, 0.16, 0.48], [x - 4.2, y + 1.52 + step * 0.15, -17.34 - step * 0.58], materials.structure, zone, "Escalera");
      }
      box(`${name} · descanso de escalera piso ${floor + 1}`, [1.5, 0.18, 1.5], [x - 4.2, y + 1.25, -19.3], materials.slab, zone, "Escalera");
      box(`${name} · bajante sanitaria piso ${floor + 1}`, [0.18, 2.4, 0.18], [x + 9.2, y + 1.38, -27.6], materials.rainwater, zone, "Red sanitaria");
      box(`${name} · montante eléctrica piso ${floor + 1}`, [0.16, 2.4, 0.16], [x + 8.7, y + 1.38, -27.6], materials.light, zone, "Red eléctrica");
      for (let unit = 0; unit < 4; unit++) {
        const ventX = x - 8.6 + unit * 5.72;
        box(`${name} · difusor de ventilación unidad ${unit + 1} piso ${floor + 1}`, [1.2, 0.08, 0.45], [ventX, y + 2.28, -19], materials.roof, zone, "Ventilación");
      }
      if (floor < 12) addMesh(new THREE.SphereGeometry(0.2, 10, 8), materials.sensor, new THREE.Vector3(x + 10.1, y + 0.9, -8.55), zone, `${name} · sensor DEMO · piso ${floor + 1}`, "Sensor DEMO");
    }
    const foliageMaterial = balconyFoliage.material as THREE.MeshStandardMaterial;
    balconyFoliage.userData = { demo: true, demoId: nextId--, demoZone: zone, demoLabel: `${name} · plantas de balcones`, demoCategory: "Jardinería vertical", ifcType: "Jardinería vertical", name: balconyFoliage.name, expressID: nextId, globalId: null, base: foliageMaterial.color.getHex(), baseOpacity: 1, tint: null };
    balconyFoliage.instanceMatrix.needsUpdate = true;
    root.add(balconyFoliage);
    box(`${name} · azotea técnica`, [25, 0.8, 24], [x, 39.65, -20], materials.roof, zone, "Azotea");
    for (let panel = 0; panel < 6; panel++) {
      const px = x - 8.5 + (panel % 3) * 7.2, pz = -25 + Math.floor(panel / 3) * 7;
      const solarPanel = box(`${name} · panel fotovoltaico ${panel + 1}`, [5.4, 0.14, 3.2], [px, 40.2, pz], materials.solar, zone, "Energía solar");
      solarPanel.rotation.x = -0.12;
      box(`${name} · cubierta verde ${panel + 1}`, [3.2, 0.18, 2.2], [x - 8.7 + (panel % 3) * 8.5, 40.17, -15 + Math.floor(panel / 3) * 7], materials.greenRoof, zone, "Cubierta verde");
    }
    for (const drainX of [-11.6, 11.6]) {
      box(`${name} · bajante de aguas pluviales`, [0.2, 39, 0.2], [x + drainX, 20, -9.3], materials.rainwater, zone, "Captación pluvial");
    }
    box(`${name} · cisterna de reutilización pluvial`, [5, 2.2, 4], [x + 13.5, 1.5, -20], materials.rainwater, zone, "Reutilización de agua");
    for (let unit = 0; unit < 4; unit++) {
      const tx = x - 8 + (unit % 2) * 15, tz = -23 + Math.floor(unit / 2) * 6;
      cylinder(`${name} · tanque elevado ${unit + 1}`, 1.35, 3.8, [tx, 42, tz], materials.garage, zone, "Tanque elevado", 20);
      box(`${name} · unidad de aire acondicionado ${unit + 1}`, [2.6, 1.2, 1.8], [x - 7 + unit * 4.6, 40.7, -13], materials.facility, zone, "Aire acondicionado");
    }
    for (let floor = 1; floor <= COMMUNITY_DEMO.floorsPerBuilding; floor++) {
      box(`${name} · señal de piso ${floor}`, [0.34, 0.12, 0.34], [x + 12.2, 1.0 + floor * 2.72, -20], materials.light, zone, "Iluminación");
    }
  }

  for (let level = 0; level < COMMUNITY_DEMO.basementLevels; level++) {
    const y = -1.55 - level * 3.35, label = `Sótano B${level + 1}`;
    const levelZone = `basement-${level + 1}` as Zone;
    box(`${label} · losa de estacionamiento`, [52, 0.35, 58], [0, y, -19], materials.garage, levelZone, "Estacionamiento");
    for (let spot = 0; spot < COMMUNITY_DEMO.parkingSpacesPerBasement; spot++) {
      const row = Math.floor(spot / 10), col = spot % 10;
      box(`${label} · estacionamiento ${String(spot + 1).padStart(3, "0")}`, [0.12, 0.06, 4.7], [-22 + row * 4.8, y + 0.21, -44 + col * 5.35], materials.parkingLine, levelZone, "Estacionamiento");
    }
    for (let car = 0; car < 9; car++) {
      const row = car % 3, col = Math.floor(car / 3);
      const vehicle = createVehicle(group(`${label} · vehículo DEMO ${car + 1}`, levelZone), materials.vehicle[car % materials.vehicle.length], materials.vehicleGlass, materials.tire, car % 4 === 3, levelZone);
      vehicle.position.set(-18 + row * 17, y + 0.22, -39 + col * 16);
    }
    for (const laneX of [-23.8, 23.8]) box(`${label} · muro perimetral`, [0.35, 2.5, 58], [laneX, y + 1.1, -19], materials.roof, levelZone, "Estacionamiento");
    box(`${label} · rampa de acceso`, [7, 0.5, 14], [-28, y + 0.4, -48], materials.concrete, levelZone, "Rampa vehicular");
  }

  const utilityZone: Zone = "utilities";
  box("Patio técnico de servicios · DEMO", [19, 0.22, 21], [63.5, 0.12, -20.5], materials.concrete, utilityZone, "Patio técnico");
  box("Cuarto de subestación eléctrica", [8.5, 4.4, 6], [60, 2.2, -15], materials.facility, utilityZone, "Subestación eléctrica");
  for (let transformer = 0; transformer < 2; transformer++) {
    const tx = 57.4 + transformer * 4.8, tz = -11.2;
    box(`Transformador de distribución ${transformer + 1}`, [2.4, 2.5, 2.1], [tx, 1.65, tz], materials.equipment, utilityZone, "Transformador");
    for (let fin = 0; fin < 5; fin++) {
      box(`Aleta de enfriamiento transformador ${transformer + 1}`, [0.12, 1.8, 1.55], [tx - 1.15 + fin * 0.48, 1.65, tz - 1.1], materials.metal, utilityZone, "Transformador");
    }
    cylinder(`Buje aislador transformador ${transformer + 1}`, 0.18, 0.75, [tx - 0.55, 3.15, tz], materials.electrical, utilityZone, "Subestación eléctrica", 12);
  }
  for (let cabinet = 0; cabinet < 6; cabinet++) {
    const x = 56 + cabinet * 2.75;
    box(`Celda de media tensión ${cabinet + 1}`, [1.65, 2.4, 1.2], [x, 1.3, -23.7], materials.electrical, utilityZone, "Celdas de media tensión");
    box(`Puerta de celda MT ${cabinet + 1}`, [1.35, 2.0, 0.08], [x, 1.28, -23.05], materials.metal, utilityZone, "Celdas de media tensión");
  }
  box("Tablero general de baja tensión", [2.8, 2.3, 0.8], [71.2, 1.25, -14], materials.electrical, utilityZone, "Tablero eléctrico");
  box("Banco de condensadores", [2.4, 1.9, 0.8], [71.2, 1.0, -17], materials.equipment, utilityZone, "Corrección de factor de potencia");
  for (let feeder = 0; feeder < 3; feeder++) {
    pipe(`Canalización eléctrica principal ${feeder + 1}`, new THREE.Vector3(60 + feeder * 2, 0.45, -12), new THREE.Vector3(60 + feeder * 2, 0.45, -5), 0.12, materials.electrical, utilityZone, "Canalización eléctrica");
  }
  box("Cuarto de generadores de emergencia", [10, 4.8, 7], [67.5, 2.4, -30], materials.facility, utilityZone, "Generadores");
  for (let generator = 0; generator < 2; generator++) {
    const x = 65 + generator * 5;
    box(`Generador eléctrico diésel ${generator + 1}`, [3.7, 1.8, 1.7], [x, 1.3, -29], materials.equipment, utilityZone, "Generadores");
    box(`Radiador generador ${generator + 1}`, [0.25, 1.35, 1.45], [x + 1.9, 1.3, -29], materials.metal, utilityZone, "Generadores");
    cylinder(`Escape de generador ${generator + 1}`, 0.14, 2.4, [x - 1.2, 3.2, -29], materials.metal, utilityZone, "Generadores");
  }
  box("Tablero de transferencia automática ATS", [2.2, 2.2, 0.55], [62.5, 1.2, -29], materials.electrical, utilityZone, "Transferencia automática");
  box("Tanque diario de combustible de respaldo", [3.2, 1.35, 1.25], [70.5, 0.85, -34], materials.metal, utilityZone, "Combustible de emergencia");
  box("Banco de baterías UPS de servicios", [3.2, 1.8, 1.2], [72, 1.0, -23], materials.equipment, utilityZone, "UPS y baterías");
  for (let battery = 0; battery < 4; battery++) {
    box(`Módulo de batería UPS ${battery + 1}`, [0.62, 1.25, 0.8], [70.8 + battery * 0.8, 0.95, -21.8], materials.electrical, utilityZone, "UPS y baterías");
  }
  box("Sala central de máquinas · DEMO", [10, 4.6, 8], [67.5, 2.3, -12], materials.facility, utilityZone, "Centro de máquinas");
  for (let pump = 0; pump < 3; pump++) {
    const x = 64 + pump * 3.2;
    cylinder(`Bomba centrífuga de agua ${pump + 1}`, 0.72, 1.2, [x, 0.85, -10.2], materials.equipment, utilityZone, "Bombeo de agua", 20);
    box(`Motor de bomba de agua ${pump + 1}`, [1.25, 0.9, 0.85], [x, 0.92, -8.9], materials.electrical, utilityZone, "Bombeo de agua");
    pipe(`Colector de impulsión de bombas ${pump + 1}`, new THREE.Vector3(x, 1.55, -10.2), new THREE.Vector3(x, 2.2, -7.2), 0.18, materials.rainwater, utilityZone, "Red hidráulica");
  }
  for (let tank = 0; tank < 2; tank++) {
    cylinder(`Tanque hidroneumático ${tank + 1}`, 0.72, 2.6, [72 + tank * 1.5, 1.45, -9.5], materials.metal, utilityZone, "Presurización de agua", 20);
  }
  box("Cuarto de tratamiento y filtración de agua", [5.2, 2.8, 3.8], [58, 1.4, -32], materials.equipment, utilityZone, "Tratamiento de agua");
  for (let filter = 0; filter < 3; filter++) {
    cylinder(`Filtro de agua ${filter + 1}`, 0.52, 1.8, [56.2 + filter * 1.7, 1.25, -29.8], materials.rainwater, utilityZone, "Tratamiento de agua", 16);
  }

  box("Estación central de regulación de gas · DEMO", [13, 0.2, 10], [-65, 0.1, 13], materials.concrete, utilityZone, "Central de gas");
  box("Gabinete ventilado de regulación de gas", [4.2, 2.5, 1.4], [-65, 1.25, 9.2], materials.gas, utilityZone, "Regulación de gas");
  for (let vessel = 0; vessel < 2; vessel++) {
    const x = -68.3 + vessel * 6.6;
    cylinder(`Tanque estacionario de gas ${vessel + 1}`, 0.92, 3.5, [x, 1.95, 15.6], materials.gas, utilityZone, "Almacenamiento de gas", 24);
    cylinder(`Soporte de tanque de gas ${vessel + 1}`, 0.16, 0.65, [x, 0.55, 15.6], materials.metal, utilityZone, "Central de gas", 12);
    cylinder(`Válvula de tanque de gas ${vessel + 1}`, 0.2, 0.38, [x, 3.9, 15.6], materials.safety, utilityZone, "Válvulas de gas", 12);
  }
  for (let manifold = 0; manifold < 3; manifold++) {
    const z = 10.5 + manifold * 1.15;
    pipe(`Colector de distribución de gas ${manifold + 1}`, new THREE.Vector3(-71, 0.9 + manifold * 0.35, z), new THREE.Vector3(-59, 0.9 + manifold * 0.35, z), 0.1, materials.gas, utilityZone, "Red de gas");
  }
  box("Válvula de corte general de gas", [0.8, 1.3, 0.8], [-58.5, 0.75, 12], materials.safety, utilityZone, "Válvulas de gas");
  cylinder("Detector ambiental de gas de central", 0.22, 0.22, [-65, 2.35, 9.8], materials.sensor, utilityZone, "Detección de gas", 12);
  const towerServicePositions: [number, string, Zone][] = [[-38, "A", "tower-a"], [0, "B", "tower-b"], [38, "C", "tower-c"]];
  for (const [x, letter, zone] of towerServicePositions) {
    pipe(`Montante de gas edificio ${letter}`, new THREE.Vector3(x + 10, 1, -28), new THREE.Vector3(x + 10, 37, -28), 0.09, materials.gas, zone, "Red de gas");
  }

  for (let well = 0; well < 2; well++) {
    const x = -69 + well * 7, z = 33;
    cylinder(`Brocal de pozo profundo ${well + 1}`, 0.8, 0.72, [x, 0.42, z], materials.concrete, utilityZone, "Pozo profundo", 24);
    cylinder(`Tubería de pozo profundo ${well + 1}`, 0.38, 2.2, [x, 1.72, z], materials.metal, utilityZone, "Pozo profundo", 20);
    box(`Cabezal y válvula de pozo ${well + 1}`, [1.3, 0.65, 1.1], [x, 2.95, z], materials.equipment, utilityZone, "Pozo profundo");
    pipe(`Impulsión de pozo ${well + 1}`, new THREE.Vector3(x, 2.8, z), new THREE.Vector3(-65, 2.8, 22), 0.11, materials.rainwater, utilityZone, "Red hidráulica");
  }
  box("Caseta de bombas de pozo y tratamiento", [8, 3.5, 5], [-64, 1.75, 26], materials.facility, utilityZone, "Bombeo de pozo");
  for (let pump = 0; pump < 2; pump++) {
    cylinder(`Bomba sumergible de pozo ${pump + 1}`, 0.38, 1.1, [-66 + pump * 4, 0.9, 25], materials.equipment, utilityZone, "Bombeo de pozo", 16);
  }

  for (let level = 0; level < COMMUNITY_DEMO.basementLevels; level++) {
    const levelZone = `basement-${level + 1}` as Zone;
    const y = -1.2 - level * 3.35;
    box(`Cuarto de máquinas y bombeo Sótano B${level + 1}`, [11, 2.65, 7], [14, y + 1.4, -44], materials.facility, levelZone, "Centro de máquinas");
    for (let pump = 0; pump < 2; pump++) {
      cylinder(`Bomba de achique B${level + 1} · ${pump + 1}`, 0.48, 0.95, [11 + pump * 2.2, y + 0.8, -42], materials.equipment, levelZone, "Bombeo de achique", 16);
      box(`Motor de achique B${level + 1} · ${pump + 1}`, [1.1, 0.7, 0.72], [11 + pump * 2.2, y + 0.85, -40.9], materials.electrical, levelZone, "Bombeo de achique");
    }
    box(`Pozo de sumidero pluvial B${level + 1}`, [2.5, 0.45, 2.5], [20, y + 0.28, -43], materials.rainwater, levelZone, "Pozo de sumidero");
    box(`Tablero eléctrico de bombas B${level + 1}`, [1.5, 1.9, 0.45], [20, y + 1.3, -40], materials.electrical, levelZone, "Tablero eléctrico");
    for (let fan = 0; fan < 2; fan++) {
      cylinder(`Extractor de estacionamiento B${level + 1} · ${fan + 1}`, 0.72, 0.42, [17 + fan * 5, y + 2.35, -48], materials.metal, levelZone, "Ventilación mecánica", 20);
    }
  }

  for (const [x, letter, zone] of towerServicePositions) {
    box(`Cuarto de máquinas de ascensores edificio ${letter}`, [8, 2.2, 5], [x + 4, 42, -28], materials.facility, zone, "Cuarto de máquinas");
    for (let motor = 0; motor < 2; motor++) {
      box(`Máquina tractora de ascensor ${letter} · ${motor + 1}`, [2, 1.1, 1.4], [x + 2 + motor * 3, 42, -26], materials.equipment, zone, "Ascensores");
      cylinder(`Polea tractora ascensor ${letter} · ${motor + 1}`, 0.58, 0.25, [x + 2 + motor * 3, 42.75, -26], materials.metal, zone, "Ascensores", 20);
      box(`Variador de frecuencia ascensor ${letter} · ${motor + 1}`, [0.7, 1.25, 0.55], [x + 2 + motor * 3, 41.5, -29], materials.electrical, zone, "Control de ascensores");
    }
    box(`Tablero eléctrico principal torre ${letter}`, [1.4, 2.1, 0.48], [x + 9.5, 1.3, -28], materials.electrical, zone, "Tablero eléctrico");
    pipe(`Montante eléctrica principal torre ${letter}`, new THREE.Vector3(x + 9.5, 2.3, -28), new THREE.Vector3(x + 9.5, 38, -28), 0.16, materials.electrical, zone, "Canalización eléctrica");
    pipe(`Montante de protección contra incendios torre ${letter}`, new THREE.Vector3(x + 8.5, 0.7, -29), new THREE.Vector3(x + 8.5, 38, -29), 0.15, materials.safety, zone, "Red contra incendios");
    pipe(`Montante hidráulica de servicios torre ${letter}`, new THREE.Vector3(x + 7.5, 0.7, -27), new THREE.Vector3(x + 7.5, 38, -27), 0.14, materials.rainwater, zone, "Red hidráulica");
    for (let floor = 0; floor < COMMUNITY_DEMO.floorsPerBuilding; floor++) {
      const y = 2.15 + floor * 2.72;
      box(`Tablero de distribución piso ${floor + 1} torre ${letter}`, [0.72, 1.25, 0.32], [x + 9.5, y, -27.6], materials.electrical, zone, "Tablero eléctrico");
      box(`Detector de humo piso ${floor + 1} torre ${letter}`, [0.35, 0.14, 0.35], [x + 6.5, y + 1.45, -19], materials.safety, zone, "Alarma contra incendios");
      box(`Rociador de techo piso ${floor + 1} torre ${letter}`, [0.38, 0.1, 0.38], [x - 1, y + 2.45, -19], materials.safety, zone, "Rociadores contra incendios");
      box(`Gabinete de manguera contra incendios piso ${floor + 1} torre ${letter}`, [0.78, 1.1, 0.32], [x - 4.2, y + 1.2, -17.5], materials.safety, zone, "Gabinete contra incendios");
      box(`Medidor y válvula de gas piso ${floor + 1} torre ${letter}`, [0.78, 0.85, 0.38], [x + 10, y + 1.1, -25.5], materials.gas, zone, "Medición de gas");
      cylinder(`Detector de gas piso ${floor + 1} torre ${letter}`, 0.12, 0.12, [x + 10, y + 1.8, -25.1], materials.sensor, zone, "Detección de gas", 12);
    }
    box(`Panel de alarma contra incendios torre ${letter}`, [1.1, 1.7, 0.3], [x + 9.5, 2.3, -25], materials.safety, zone, "Alarma contra incendios");
    box(`Panel de control de acceso torre ${letter}`, [0.75, 1.3, 0.28], [x, 1.2, -5.6], materials.electrical, zone, "Control de acceso");
    box(`Videoportero de acceso torre ${letter}`, [0.25, 0.65, 0.18], [x + 1.8, 1.35, -5.5], materials.sensor, zone, "Intercomunicador");
    cylinder(`Pararrayos torre ${letter}`, 0.08, 2.4, [x, 42.1, -20], materials.metal, zone, "Protección contra rayos", 10);
  }

  for (const [x, z] of [[-70, -68], [-25, -68], [25, -68], [70, -68], [-87, -30], [-87, 30], [87, -30], [87, 30], [-70, 68], [0, 68], [70, 68]] as const) {
    cylinder("Poste de distribución eléctrica", 0.22, 9, [x, 4.5, z], materials.structure, utilityZone, "Poste eléctrico", 14);
    cylinder("Cruceta de poste eléctrico", 0.1, 4.2, [x, 8.25, z], materials.metal, utilityZone, "Poste eléctrico", 10).rotation.z = Math.PI / 2;
    for (let insulator = 0; insulator < 3; insulator++) {
      cylinder(`Aislador de poste ${insulator + 1}`, 0.13, 0.42, [x - 1.4 + insulator * 1.4, 8.62, z], materials.electrical, utilityZone, "Poste eléctrico", 10);
    }
  }
  for (const z of [-68, 68]) {
    const poles = z < 0 ? [-70, -25, 25, 70] : [-70, 0, 70];
    for (let span = 0; span < poles.length - 1; span++) {
      for (let phase = 0; phase < 3; phase++) {
        pipe(`Línea aérea eléctrica ${z < 0 ? "norte" : "sur"} · fase ${phase + 1}`, new THREE.Vector3(poles[span], 8.75, z + phase * 0.28), new THREE.Vector3(poles[span + 1], 8.75, z + phase * 0.28), 0.035, materials.cable, utilityZone, "Línea eléctrica aérea");
      }
    }
  }
  for (const x of [-87, 87]) {
    for (let phase = 0; phase < 3; phase++) {
      pipe(`Línea aérea eléctrica ${x < 0 ? "oeste" : "este"} · fase ${phase + 1}`, new THREE.Vector3(x, 8.75, -30 + phase * 0.28), new THREE.Vector3(x, 8.75, 30 + phase * 0.28), 0.035, materials.cable, utilityZone, "Línea eléctrica aérea");
    }
  }
  for (let hydrant = 0; hydrant < 8; hydrant++) {
    const x = -65 + (hydrant % 4) * 43, z = hydrant < 4 ? -48 : 52;
    cylinder(`Hidrante exterior contra incendios ${hydrant + 1}`, 0.22, 1.1, [x, 0.65, z], materials.safety, utilityZone, "Hidrantes exteriores", 12);
    box(`Gabinete de emergencia exterior ${hydrant + 1}`, [0.62, 1.2, 0.35], [x + 1.2, 0.8, z], materials.safety, utilityZone, "Seguridad contra incendios");
  }

  box("Barrera vehicular de entrada", [0.5, 0.32, 0.5], [7, 1.45, -54], materials.safety, "security", "Control de acceso");
  box("Lector de tarjetas peatonal", [0.24, 1.2, 0.24], [-4.6, 0.6, -51.6], materials.electrical, "security", "Control de acceso");
  box("Intercomunicador de portería", [0.22, 0.7, 0.2], [-5.2, 1.2, -52.1], materials.sensor, "security", "Intercomunicador");
  for (let bollard = 0; bollard < 5; bollard++) {
    cylinder(`Bolardo de control vehicular ${bollard + 1}`, 0.2, 0.9, [10 + bollard * 1.15, 0.45, -51.5], materials.safety, "security", "Control de acceso", 12);
  }
  box("Panel de detección de incendios del conjunto", [1.2, 1.8, 0.35], [2.5, 1.5, -51.8], materials.safety, "security", "Alarma contra incendios");
  box("Sirena y estrobo de alarma general", [0.7, 0.35, 0.28], [3.4, 3.2, -52], materials.safety, "security", "Alarma contra incendios");

  box("Piscina principal", [22, 0.6, 12], [49, 0.1, 39], materials.water, "amenities", "Piscina");
  box("Solárium y terraza", [27, 0.22, 16], [49, 0.02, 39], materials.concrete, "amenities", "Piscina");
  box("Cancha deportiva de césped sintético", [31, 0.2, 19], [0, 0.02, 47], materials.sport, "amenities", "Cancha sintética");
  box("Cancha de tenis", [19, 0.2, 11], [37, 0.02, 48], materials.sportAlt, "amenities", "Cancha de tenis");
  box("Red de cancha de tenis", [0.16, 1, 9.5], [37, 0.72, 48], materials.parkingLine, "amenities", "Cancha de tenis");
  for (const goalX of [-13.5, 13.5]) box("Arco de cancha sintética", [0.5, 2.3, 5], [goalX, 1.3, 47], materials.parkingLine, "amenities", "Cancha sintética");
  for (const [cx, cz, width, depth] of [[0, 47, 29, 17], [37, 48, 17, 9]] as const) {
    box("Demarcación de cancha", [width, 0.035, 0.18], [cx, 0.16, cz - depth / 2], materials.parkingLine, "amenities", "Cancha");
    box("Demarcación de cancha", [width, 0.035, 0.18], [cx, 0.16, cz + depth / 2], materials.parkingLine, "amenities", "Cancha");
    box("Demarcación de cancha", [0.18, 0.035, depth], [cx - width / 2, 0.16, cz], materials.parkingLine, "amenities", "Cancha");
    box("Demarcación de cancha", [0.18, 0.035, depth], [cx + width / 2, 0.16, cz], materials.parkingLine, "amenities", "Cancha");
  }
  box("Gimnasio del conjunto", [20, 6, 14], [-52, 3, 3], materials.facility, "amenities", "Gimnasio");
  for (let machine = 0; machine < 4; machine++) {
    box(`Equipo de gimnasio DEMO ${machine + 1}`, [0.8, 2.1, 0.8], [-58 + machine * 4, 1.2, 10.1], materials.roof, "amenities", "Gimnasio");
    cylinder(`Bicicleta de gimnasio DEMO ${machine + 1}`, 0.55, 0.14, [-58 + machine * 4, 0.9, 8.5], materials.vehicle[0], "amenities", "Gimnasio");
  }
  box("Centro de eventos", [28, 8, 18], [48, 4, -3], materials.facility, "amenities", "Centro de eventos");
  box("Cancha de juegos infantiles", [19, 0.2, 13], [54, 0.02, 20], materials.grassLight, "amenities", "Juegos infantiles");
  for (const [x, z] of [[49, 18], [57, 18], [53, 24]] as const) {
    cylinder("Torre de juego infantil", 0.22, 2.5, [x, 1.3, z], materials.vehicle[2], "amenities", "Juegos infantiles");
  }
  for (const [x, z, radius] of [[0, 17, 5], [0, 17, 3.6], [0, 17, 2.2]] as const) {
    cylinder("Pileta ornamental del parque", radius, 0.45, [x, 0.18, z], materials.fountain, "landscape", "Pileta ornamental");
    cylinder("Agua de la pileta", radius * 0.8, 0.16, [x, 0.44, z], materials.water, "landscape", "Pileta ornamental");
  }
  for (let lamp = 0; lamp < 28; lamp++) {
    const x = -65 + (lamp % 7) * 21.6, z = -56 + Math.floor(lamp / 7) * 37;
    cylinder(`Luminaria peatonal ${lamp + 1}`, 0.12, 3.7, [x, 1.9, z], materials.roof, "landscape", "Iluminación");
    cylinder(`Luz peatonal ${lamp + 1}`, 0.34, 0.18, [x, 3.8, z], materials.light, "landscape", "Iluminación");
  }
  box("Caseta de acceso y vigilancia DEMO", [8, 3.2, 6], [0, 1.6, -55], materials.facility, "security", "Caseta de vigilancia");
  box("Control de acceso vehicular DEMO", [0.5, 2.4, 0.5], [7, 1.2, -54], materials.light, "security", "Control de acceso");
  for (let camera = 0; camera < COMMUNITY_DEMO.cameraFeeds; camera++) {
    const x = -67 + (camera % 4) * 44.6, z = camera < 4 ? -59 : 58;
    cylinder(`Poste de cámara DEMO ${camera + 1}`, 0.1, 4.2, [x, 2.1, z], materials.roof, "security", "Cámara DEMO");
    box(`Cámara virtual CAM ${String(camera + 1).padStart(2, "0")}`, [0.72, 0.42, 0.9], [x, 4.3, z], materials.sensor, "security", "Cámara DEMO");
  }
  for (let point = 0; point < 6; point++) {
    const x = -44 + point * 17.6;
    addMesh(new THREE.SphereGeometry(0.24, 10, 8), materials.sensor, new THREE.Vector3(x, 0.34, 36), "amenities", `Punto de medición DEMO ${point + 1}`, "Sensor DEMO");
  }

  for (let i = 0; i < COMMUNITY_DEMO.simulatedVehicles; i++) {
    const car = group(`${i % 3 === 0 ? "Camioneta" : "Automóvil"} DEMO ${String(i + 1).padStart(2, "0")} · circulación simulada`, "road");
    const vehicle = createVehicle(car, materials.vehicle[i % materials.vehicle.length], materials.vehicleGlass, materials.tire, i % 3 === 0, "road");
    vehicle.scale.setScalar(i % 3 === 0 ? 1.12 : 0.94);
    car.userData.roadRoute = "perimetral";
    animated.push({ object: car, phase: (i / COMMUNITY_DEMO.simulatedVehicles) * Math.PI * 2, kind: "car" });
  }
  for (let i = 0; i < COMMUNITY_DEMO.simulatedPeople; i++) {
    const person = group(`Persona visitante DEMO ${String(i + 1).padStart(2, "0")}`, "landscape");
    createPerson(person, materials.clothes[i % materials.clothes.length], materials.skin);
    animated.push({ object: person, phase: (i / COMMUNITY_DEMO.simulatedPeople) * Math.PI * 2, kind: "person", interactionPair: i >= 12 ? Math.floor((i - 12) / 2) : -1, interactionSide: i % 2 ? 1 : -1 });
  }

  function update(now: number) {
    const time = now * 0.00012;
    for (const actor of animated) {
      const { object, phase, kind } = actor;
      if (kind === "car") {
        const distance = (now * 0.008 + (phase / (Math.PI * 2)) * vehicleRouteLength) % vehicleRouteLength;
        const progress = distance / vehicleRouteLength;
        const position = vehicleRoute.getPointAt(progress);
        const tangent = vehicleRoute.getTangentAt(progress);
        object.position.copy(position);
        object.rotation.y = Math.atan2(-tangent.z, tangent.x);
        object.userData.roadProgress = progress;
      } else if (kind === "person" && (actor.interactionPair ?? -1) >= 0) {
        const pairCenters: [number, number][] = [[0, 20], [49, 39], [53, 20]];
        const [cx, cz] = pairCenters[actor.interactionPair!];
        const side = actor.interactionSide ?? -1;
        object.position.set(cx + side * 0.9, 0.05, cz + Math.sin(time + phase) * 0.16);
        object.rotation.y = side > 0 ? -Math.PI / 2 : Math.PI / 2;
        const arm = object.getObjectByName("left-arm");
        if (arm) arm.rotation.z = Math.sin(now * 0.003 + phase) * 0.32;
      } else if (kind === "person") {
        const angle = time * 0.55 + phase;
        object.position.set(Math.cos(angle) * 19 + Math.sin(phase * 2) * 4, 0.05, 9 + Math.sin(angle) * 13);
        object.rotation.y = -angle;
      } else {
        object.position.y = 0.8 + ((time * 3 + phase) % 38);
      }
    }
  }
  update(0);
  return { root, update };
}

function createVehicle(parent: THREE.Group, body: THREE.Material, glass: THREE.Material, tire: THREE.Material, van: boolean, zone: Zone): THREE.Group {
  const vehicle = new THREE.Group();
  const length = van ? 3.5 : 3.05, height = van ? 1.45 : 1.1;
  const bodyMesh = new THREE.Mesh(new THREE.BoxGeometry(length, height * 0.48, 1.65), body);
  bodyMesh.position.y = height * 0.42;
  vehicle.add(bodyMesh);
  const cabin = new THREE.Mesh(new THREE.BoxGeometry(length * 0.56, height * 0.45, 1.38), glass);
  cabin.position.set(-0.15, height * 0.82, 0);
  vehicle.add(cabin);
  for (const x of [-length * 0.32, length * 0.32]) for (const z of [-0.78, 0.78]) {
    const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.33, 0.33, 0.2, 12), tire);
    wheel.rotation.x = Math.PI / 2;
    wheel.position.set(x, 0.28, z);
    vehicle.add(wheel);
  }
  vehicle.traverse((child) => {
    if (child instanceof THREE.Mesh) {
      child.material = (child.material as THREE.Material).clone();
      child.castShadow = true;
      child.userData = { demo: true, demoZone: zone, demoCategory: van ? "Camioneta" : "Automóvil", demoLabel: `${van ? "Camioneta" : "Automóvil"} en circulación DEMO`, name: `${van ? "Camioneta" : "Automóvil"} DEMO`, ifcType: van ? "Camioneta" : "Automóvil", expressID: -500, globalId: null, base: (child.material as THREE.MeshStandardMaterial).color?.getHex() ?? 0xffffff, baseOpacity: 1, tint: null };
    }
  });
  parent.add(vehicle);
  return vehicle;
}

function createPerson(parent: THREE.Group, clothes: THREE.Material, skin: THREE.Material): void {
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.27, 0.7, 4, 7), clothes);
  torso.position.y = 0.78;
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.21, 10, 8), skin);
  head.position.y = 1.48;
  const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.1, 0.4, 3, 5), clothes);
  leg.position.set(0, 0.2, 0);
  const armLeft = new THREE.Mesh(new THREE.CapsuleGeometry(0.07, 0.38, 3, 5), clothes);
  armLeft.position.set(-0.3, 0.83, 0);
  armLeft.rotation.z = -0.22;
  armLeft.name = "left-arm";
  const armRight = new THREE.Mesh(new THREE.CapsuleGeometry(0.07, 0.38, 3, 5), clothes);
  armRight.position.set(0.3, 0.83, 0);
  armRight.rotation.z = 0.22;
  for (const mesh of [torso, head, leg, armLeft, armRight]) {
    mesh.material = (mesh.material as THREE.Material).clone();
    mesh.castShadow = true;
    mesh.userData = { demo: true, demoZone: "landscape", demoCategory: "Persona simulada", demoLabel: "Visitante en recorrido peatonal · DEMO", name: "Persona visitante DEMO", ifcType: "Persona simulada", expressID: -501, globalId: null, base: (mesh.material as THREE.MeshStandardMaterial).color?.getHex() ?? 0xffffff, baseOpacity: 1, tint: null };
    parent.add(mesh);
  }
}
