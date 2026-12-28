import { describe, expect, it } from "vitest";
import { buildViewerHtml, type ExportMesh } from "./viewerExport";

const triangle = (ifcType: string, alpha = 1): ExportMesh => ({
  ifcType, positions: [0, 0, 0, 1, 0, 0, 0, 1, 0], indices: [0, 1, 2], color: [1, 0, 0, alpha],
});
const embedded = (html: string) => JSON.parse(html.match(/var D=(\{.*\});/)![1]);

describe("buildViewerHtml", () => {
  it("genera un HTML autónomo con los opacos antes de los translúcidos", () => {
    const html = buildViewerHtml([triangle("IFCWINDOW", 0.4), triangle("IFCCOLUMN"), triangle("IFCCOLUMN")], "Edificio");
    expect(html).not.toMatch(/src=|https?:\/\//);
    expect(embedded(html).groups).toEqual([
      { type: "IFCCOLUMN", start: 0, count: 6, alpha: false },
      { type: "IFCWINDOW", start: 6, count: 3, alpha: true },
    ]);
  });

  it("escapa el título y el tipo para que no inyecten marcado", () => {
    const html = buildViewerHtml([triangle("</script><b>")], "<img onerror=x>");
    expect(html).not.toContain("<img");
    expect(html.match(/<\/script>/g)).toHaveLength(1);
  });

  it("rechaza un modelo sin geometría", () => {
    expect(() => buildViewerHtml([], "x")).toThrow("geometría");
  });
});
