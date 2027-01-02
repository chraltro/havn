import type { Size } from "../../dashboardFlow";

export interface Cell {
  w: number;
  h: number;
}

/**
 * How many columns and rows each field takes, where nobody has arranged them: the first that is a number is four times
 * as large, the next stand beside it, and the rest fill their rows. Nothing leaves a hole.
 * `before` is how many at the front are words or a picture: they stand over it, each as wide as the page.
 */
export function mosaic(sizes: Size[], columns: number, before = 0): Cell[] {
  const out: Cell[] = sizes.slice(0, before).map(() => ({ w: columns, h: 1 }));
  const rest = sizes.slice(before);
  if (!rest.length) return out;
  if (columns === 1) return sizes.map(() => ({ w: 1, h: 1 }));
  const beside = columns - 2;
  if (!beside || rest.length === 1) out.push({ w: columns, h: 1 });
  else {
    out.push({ w: 2, h: 2 });
    const n = Math.min(rest.length - 1, beside * 2);
    if (n === 1) out.push({ w: beside, h: 2 });
    else {
      const above = Math.min(beside, Math.floor(n / 2));
      for (const row of [above, n - above]) for (let i = 0; i < row; i++) out.push({ w: Math.floor(beside / row) + (i < beside % row ? 1 : 0), h: 1 });
    }
  }
  let left = columns;
  for (const size of sizes.slice(out.length)) {
    const w = Math.min(columns, size === "full" ? columns : size === "wide" ? 2 : 1);
    if (w > left) {
      out[out.length - 1].w += left;
      left = columns;
    }
    out.push({ w, h: 1 });
    left = left - w || columns;
  }
  if (left < columns) out[out.length - 1].w += left;
  return out;
}
