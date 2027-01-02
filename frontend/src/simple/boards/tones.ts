import type { Tile } from "../dashboards";
import { drawsMonths } from "./draws";

/** Its own ground: what somebody has chosen for it is what it has. */
const OWN = "";

const isWords = (x: Tile) => x.form === "text" || !!x.image || !!x.filter;
/** Another chart than the usual for its numbers was chosen for it. */
const isMade = (x: Tile) => x.made?.widget_type === "chart" && x.made.rows.length > 0;
const isNumber = (x: Tile) => !isMade(x) && !x.picture && (x.form === "figure" || (x.value !== null && x.value !== undefined && drawsMonths(x)));

/**
 * The ground of each field: the first stands on the dark one, the other numbers on the light one, and the rest on the
 * page's. The first also has the most room (`hb-first`), whatever it stands on. A chart whose colours somebody has chosen stands where they were chosen for.
 */
export function tones(tiles: Tile[], themed: boolean): string[] {
  const first = tiles.findIndex((x) => !isWords(x) && !isMade(x));
  return tiles.map((x, i) => {
    const ground = themed || x.background ? OWN : isWords(x) ? "hb-words" : i === first ? "hb-deep" : isNumber(x) ? "hb-pale" : "hb-white";
    return i === first ? `hb-first ${ground}`.trim() : ground;
  });
}

/** How many at the front are words or a picture. */
export const before = (tiles: Tile[]): number => {
  const at = tiles.findIndex((x) => !isWords(x));
  return at < 0 ? tiles.length : at;
};
