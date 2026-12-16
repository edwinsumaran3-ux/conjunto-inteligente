// @vitest-environment node
import { describe, expect, it } from "vitest";
import { COMMUNITY_DEMO, createCommunityDemo } from "./communityDemo";

describe("conjunto residencial DEMO", () => {
  it("deriva de la configuración las viviendas y estacionamientos anunciados", () => {
    expect(COMMUNITY_DEMO.buildings * COMMUNITY_DEMO.floorsPerBuilding * COMMUNITY_DEMO.apartmentsPerFloor).toBe(168);
    expect(COMMUNITY_DEMO.basementLevels * COMMUNITY_DEMO.parkingSpacesPerBasement).toBe(300);
  });

  it("construye los tres edificios, sus plantas y las 300 plazas seleccionables", () => {
    const scene = createCommunityDemo();
    const categories = new Map<string, number>();
    let parkingBays = 0;
    const parkingByLevel = [0, 0, 0];
    let frontWindows = 0;
    let rearWindows = 0;
    let sensors = 0;
    let structuralMembers = 0;
    let solarPanels = 0;
    let greenRoofs = 0;
    let rainwaterFeatures = 0;
    let balconyPlanting = 0;
    let utilityZoneItems = 0;
    let floorGasMeters = 0;
    let floorFireCabinets = 0;
    scene.root.traverse((object) => {
      const category = String(object.userData.demoCategory ?? "");
      if (category) categories.set(category, (categories.get(category) ?? 0) + 1);
      if (object.userData.demoZone === "utilities" && category) utilityZoneItems++;
      const label = String(object.userData.demoLabel ?? "");
      if (/Medidor y válvula de gas piso \d+ torre [A-C]$/.test(label)) floorGasMeters++;
      if (/Gabinete de manguera contra incendios piso \d+ torre [A-C]$/.test(label)) floorFireCabinets++;
      if (/estacionamiento \d{3}$/.test(label)) {
        parkingBays++;
        const level = Number(label.match(/Sótano B([1-3])/)?.[1]);
        parkingByLevel[level - 1]++;
      }
      if (/ventana departamento \d+ piso \d+$/.test(label)) frontWindows++;
      if (/ventana posterior \d+ piso \d+$/.test(label)) rearWindows++;
      if (category === "Sensor DEMO") sensors++;
      if (category === "Estructura") structuralMembers++;
      if (category === "Energía solar") solarPanels++;
      if (category === "Cubierta verde") greenRoofs++;
      if (category === "Captación pluvial" || category === "Reutilización de agua") rainwaterFeatures++;
      if (category === "Jardinería vertical") balconyPlanting++;
    });
    expect(categories.get("Piso residencial")).toBe(42);
    expect(parkingBays).toBe(300);
    expect(parkingByLevel).toEqual([100, 100, 100]);
    expect(frontWindows).toBe(168);
    expect(rearWindows).toBe(168);
    expect(structuralMembers).toBeGreaterThan(400);
    expect(solarPanels).toBe(18);
    expect(greenRoofs).toBe(18);
    expect(rainwaterFeatures).toBe(9);
    expect(balconyPlanting).toBeGreaterThan(170);
    expect(categories.get("Ascensores")).toBeGreaterThan(3);
    expect(categories.get("Tanque elevado")).toBe(12);
    expect(categories.get("Aire acondicionado")).toBe(12);
    expect(sensors).toBe(COMMUNITY_DEMO.simulatedSensors);
    expect(categories.get("Cámara DEMO")).toBe(16);
    expect(categories.get("Piscina")).toBeGreaterThan(1);
    expect(categories.get("Cancha sintética")).toBeGreaterThan(0);
    expect(categories.get("Cancha de tenis")).toBeGreaterThan(0);
    expect(categories.get("Gimnasio")).toBeGreaterThan(1);
    expect(categories.get("Centro de eventos")).toBe(1);
    expect(categories.get("Juegos infantiles")).toBeGreaterThan(0);
    expect(utilityZoneItems).toBeGreaterThan(100);
    expect(categories.get("Transformador")).toBeGreaterThan(1);
    expect(categories.get("Celdas de media tensión")).toBe(12);
    expect(categories.get("Tablero eléctrico")).toBeGreaterThan(40);
    expect(categories.get("Generadores")).toBeGreaterThan(5);
    expect(categories.get("UPS y baterías")).toBeGreaterThan(4);
    expect(categories.get("Poste eléctrico")).toBeGreaterThanOrEqual(55);
    expect(categories.get("Línea eléctrica aérea")).toBeGreaterThanOrEqual(20);
    expect(categories.get("Almacenamiento de gas")).toBe(2);
    expect(categories.get("Red de gas")).toBeGreaterThan(5);
    expect(categories.get("Pozo profundo")).toBe(6);
    expect(categories.get("Bombeo de achique")).toBe(12);
    expect(floorGasMeters).toBe(42);
    expect(floorFireCabinets).toBe(42);
    expect(categories.get("Rociadores contra incendios")).toBe(42);
    expect(categories.get("Hidrantes exteriores")).toBe(8);
  });

  it("anima vehículos y peatones en el ciclo de simulación local", () => {
    const scene = createCommunityDemo();
    const vehicles = scene.root.children.filter((object) => object.type === "Group" && object.name.includes("circulación simulada"));
    const people = scene.root.children.filter((object) => object.type === "Group" && object.name.includes("Persona visitante DEMO"));
    expect(vehicles).toHaveLength(COMMUNITY_DEMO.simulatedVehicles);
    expect(people).toHaveLength(COMMUNITY_DEMO.simulatedPeople);
    const before = vehicles[0].position.toArray();
    scene.update(45_000);
    expect(vehicles[0].position.toArray()).not.toEqual(before);
  });

  it("mantiene todos los vehículos sobre la vía perimetral en cada tramo y curva", () => {
    const scene = createCommunityDemo();
    const vehicles = scene.root.children.filter((object) => object.userData.roadRoute === "perimetral");
    const onPavedRoad = (x: number, z: number) =>
      (x >= -83 && x <= 83 && (z >= -66 && z <= -58 || z >= 58 && z <= 66))
      || (z >= -58 && z <= 58 && (x >= 75 && x <= 83 || x >= -83 && x <= -75));

    expect(vehicles).toHaveLength(COMMUNITY_DEMO.simulatedVehicles);
    for (const timestamp of [0, 5_000, 10_000, 20_000, 30_000, 45_000, 60_000]) {
      scene.update(timestamp);
      for (const vehicle of vehicles) {
        expect(onPavedRoad(vehicle.position.x, vehicle.position.z)).toBe(true);
      }
    }
  });
});
