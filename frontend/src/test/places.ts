import type { Asked, GeoMap } from "../charts/geo";

/** Places the tests know: where they are on a map of 1000 by 500, and the area each is in. */
const KNOWN: Record<string, [number, number, string, number?]> = {
  Europe: [500, 250, "continent:europe", 240],
  Nordics: [500, 250, "continent:nordics", 60],
  Oslo: [500, 400, "region:03"],
  Bergen: [200, 380, "region:46"],
  Voss: [240, 360, "region:46"],
  x: [100, 100, "region:x"],
  y: [500, 200, "region:y"],
  z: [900, 300, "region:z"],
};

/** A map as the server would send it, for a test that has no server. Everything that was asked for is in its credit. */
export function fakeMap(asked: Asked | null): GeoMap | null | undefined {
  if (!asked) return undefined;
  const { names, by, view, level, country } = JSON.parse(asked.body) as { names: (string | null)[]; by?: string; view?: string; level?: string; country?: string };
  const areas: GeoMap["areas"] = {};
  const marks = names.flatMap((name, at) => {
    const [x, y, area, half = 80] = KNOWN[name ?? ""] ?? [];
    if (x === undefined || y === undefined) return [];
    const filled = by && by !== "circles" ? area! : null;
    if (filled) areas[filled] = [[x - half, y - half, x + half, y - half, x + half, y + half, x - half, y + half]];
    return [{ at, name: filled ?? name!, nb: filled ?? name!, x, y, area: filled }];
  });
  if (!marks.length) return null;
  const unknown = names.flatMap((name, i) => (name && !KNOWN[name] ? [i] : []));
  return { width: 1000, height: 500, land: "M0 0l1000 0 0 500z", lines: "", marks, areas, unknown, level: "town", credit: ["Natural Earth", view, level, country].filter(Boolean).join(" ") };
}
