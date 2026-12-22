// @vitest-environment node
import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { createEquipmentProxyMeshes, fitCameraPose, ifcDisplayColor, ifcFacadeColor, ifcMaterialPreview, interiorCameraViews, pickThroughRoofSurface } from "./scene3d";

const identity = { globalId: "pump-guid", expressID: 7, name: "Bomba B1", ifcType: "IFCPUMP" };

function bounds(x: number, y: number, z: number) {
  return new THREE.Box3(new THREE.Vector3(0, 0, 0), new THREE.Vector3(x, y, z));
}

function unionBounds(meshes: THREE.Mesh[]) {
  const result = new THREE.Box3();
  meshes.forEach((mesh) => result.expandByObject(mesh));
  return result;
}

describe("representación 3D paramétrica de activos IFC", () => {
  it("deja ver las vigas a través de cubiertas IfcRoof y losas ROOF sin volver translúcidas las losas de piso", () => {
    const roof = ifcMaterialPreview("IFCROOF", 1, false, false);
    const roofSlab = ifcMaterialPreview("IFCSLAB", 1, false, false, "ROOF");
    const floorSlab = ifcMaterialPreview("IFCSLAB", 1, false, false, "FLOOR");
    const roofCovering = ifcMaterialPreview("IFCCOVERING", 1, false, false, "ROOFING");
    const beam = ifcMaterialPreview("IFCBEAM", 1, false, false);

    expect(roof).toEqual({ transparent: true, opacity: 0.32, depthWrite: false, renderOrder: 1 });
    expect(roofSlab).toEqual(roof);
    expect(roofCovering).toEqual(roof);
    expect(floorSlab).toEqual({ transparent: false, opacity: 1, depthWrite: true, renderOrder: 0 });
    expect(beam).toEqual({ transparent: false, opacity: 1, depthWrite: true, renderOrder: 0 });
  });

  it("permite seleccionar elementos detrás de la cubierta translúcida sin perder la selección de la cubierta", () => {
    const roof = new THREE.Mesh(
      new THREE.BoxGeometry(4, 0.2, 4),
      new THREE.MeshBasicMaterial(),
    );
    roof.position.y = 2;
    roof.userData = { ifcType: "IFCSLAB", predefinedType: "ROOF" };
    const beam = new THREE.Mesh(
      new THREE.BoxGeometry(0.2, 0.2, 4),
      new THREE.MeshBasicMaterial(),
    );
    beam.position.y = 1.4;
    beam.userData = { ifcType: "IFCBEAM" };
    roof.updateMatrixWorld(true);
    beam.updateMatrixWorld(true);
    const raycaster = new THREE.Raycaster(
      new THREE.Vector3(0, 3, 0),
      new THREE.Vector3(0, -1, 0),
    );
    const hits = raycaster.intersectObjects([roof, beam]);

    expect(hits[0].object).toBe(roof);
    expect(pickThroughRoofSurface(hits)?.object).toBe(beam);
    expect(pickThroughRoofSurface([hits[0]])?.object).toBe(roof);

    roof.userData.predefinedType = "FLOOR";
    expect(pickThroughRoofSurface(hits)?.object).toBe(roof);
  });

  it("mantiene la fachada IFC blanca y permite cambiar su color sin alterar otras clases", () => {
    const white = new THREE.Color(0xffffff);
    expect(ifcDisplayColor("IFCWALL", white).getHex()).toBe(0xffffff);
    expect(ifcFacadeColor("IFCWALLSTANDARDCASE", white, 0xf0d0b0).getHex()).toBe(0xf0d0b0);
    expect(ifcFacadeColor("IFCFURNISHINGELEMENT", white, 0xf0d0b0).getHex()).not.toBe(0xf0d0b0);
    expect(ifcDisplayColor("IFCFURNISHINGELEMENT", new THREE.Color(0xfafafa)).getHex()).toBe(0xfafafa);
  });

  it("mantiene una distancia de encuadre válida al enfocar un activo", () => {
    const pose = fitCameraPose(new THREE.Vector3(18, 14, 18), new THREE.Vector3(5, 4.5, -4), bounds(2, 1, 1));
    expect(pose.target.toArray()).toEqual([1, 0.5, 0.5]);
    expect(pose.position.distanceTo(pose.target)).toBeGreaterThan(5);
    expect(pose.position.x).toBeGreaterThan(pose.target.x);
    expect(pose.position.z).toBeGreaterThan(pose.target.z);
  });

  it("representa una bomba horizontal con piezas mecánicas y giro X", () => {
    const meshes = createEquipmentProxyMeshes(identity, bounds(2, 1, 1));
    const geometryTypes = new Set(meshes.map((mesh) => mesh.geometry.type));
    expect(meshes.length).toBeGreaterThan(12);
    expect(geometryTypes).toContain("CylinderGeometry");
    expect(geometryTypes).toContain("SphereGeometry");
    expect(geometryTypes).toContain("TorusGeometry");
    expect(meshes.length).toBeGreaterThan(40);
    expect(unionBounds(meshes).min.toArray().every((value) => value >= -0.02)).toBe(true);
    expect(unionBounds(meshes).max.toArray().every((value, axis) => value <= [2, 1, 1][axis] + 0.02)).toBe(true);
    expect(meshes.some((mesh) => Math.abs(mesh.rotation.z) > 1)).toBe(true);
    expect(new Set(meshes.map((mesh) => (mesh.material as THREE.MeshStandardMaterial).color.getHex())).size).toBeGreaterThan(2);
  });

  it("orienta el eje del motor Z cuando el IFC es más largo en profundidad", () => {
    const meshes = createEquipmentProxyMeshes(identity, bounds(1, 1, 2));
    expect(meshes.some((mesh) => Math.abs(mesh.rotation.x) > 1)).toBe(true);
    const result = unionBounds(meshes);
    expect(result.min.toArray().every((value) => value >= -0.02)).toBe(true);
    expect(result.max.toArray().every((value, axis) => value <= [1, 1, 2][axis] + 0.02)).toBe(true);
  });

  it("usa un cuerpo cilíndrico y anillos para tanques, no una caja", () => {
    const meshes = createEquipmentProxyMeshes({ ...identity, ifcType: "IFCTANK" }, bounds(1, 2, 1));
    expect(meshes.length).toBeGreaterThan(10);
    expect(meshes.some((mesh) => mesh.geometry.type === "CylinderGeometry")).toBe(true);
    expect(meshes.some((mesh) => mesh.geometry.type === "TorusGeometry")).toBe(true);
    expect(meshes.every((mesh) => mesh.geometry.type !== "BoxGeometry")).toBe(true);
  });

  it("no genera proxies para otras clases IFC", () => {
    expect(createEquipmentProxyMeshes({ ...identity, ifcType: "IFCWALL" }, bounds(2, 1, 1))).toEqual([]);
  });
});

describe("cámaras interiores a partir de geometría IfcSpace", () => {
  it("propone vistas en las esquinas interiores de un espacio con volumen válido", () => {
    const space = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 3), new THREE.MeshBasicMaterial());
    space.position.set(1, 0, 2);
    space.userData = { ifcType: "IFCSPACE", expressID: 22 };

    const views = interiorCameraViews([space]);

    expect(views).toHaveLength(4);
    for (const view of views) {
      expect(view.position.y).toBeCloseTo(0.1);
      expect(view.position.x).toBeGreaterThan(-1);
      expect(view.position.x).toBeLessThan(3);
      expect(view.position.z).toBeGreaterThan(0.5);
      expect(view.position.z).toBeLessThan(3.5);
      expect(view.target.x).toBeCloseTo(1);
      expect(view.target.y).toBeCloseTo(0.1);
      expect(view.target.z).toBeCloseTo(2);
    }
  });

  it("no ofrece cámaras para clases distintas ni espacios sin altura navegable", () => {
    const wall = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 3), new THREE.MeshBasicMaterial());
    wall.userData = { ifcType: "IFCWALL", expressID: 23 };
    const shallowSpace = new THREE.Mesh(new THREE.BoxGeometry(4, 1.8, 3), new THREE.MeshBasicMaterial());
    shallowSpace.userData = { ifcType: "IFCSPACE", expressID: 24 };

    expect(interiorCameraViews([wall])).toEqual([]);
    expect(interiorCameraViews([shallowSpace])).toEqual([]);
  });
});