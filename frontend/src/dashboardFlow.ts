import { GRID_COLS } from "./gridLayout";

/*
 * How the widgets of a dashboard that nobody has arranged stand: beside each other as they fit, in the order they
 * have. Both views use this, so that the same dashboard is the same page in both.
 */

export type Size = "small" | "wide" | "full";

export interface Place {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** From these widths of the window more of them stand beside each other. simple.css has the same numbers. */
const BROAD = 2100;
const FOUR = 1500;

/**
 * How many of `columns` each tile takes. The last tile of a row takes what the
 * others leave, so a row has no hole in it.
 */
export function spans(sizes: Size[], columns: number): number[] {
  const out: number[] = [];
  let left = columns;
  for (const size of sizes) {
    const span = size === "full" ? columns : size === "wide" ? 2 : 1;
    if (span > left) {
      out[out.length - 1] += left;
      left = columns;
    }
    out.push(span);
    left = left - span || columns;
  }
  if (out.length && left < columns) out[out.length - 1] += left;
  return out;
}

/**
 * How many sixths of the page each tile takes. Two wide ones that follow each
 * other share a row, so that neither is stretched across all of it.
 */
export function sixths(sizes: Size[]): number[] {
  const out = spans(sizes, 3).map((n) => n * 2);
  for (let i = 0; i + 1 < out.length; i++)
    if (sizes[i] === "wide" && sizes[i + 1] === "wide" && out[i] === 6 && out[i + 1] === 6) out[i] = out[++i] = 3;
  return out;
}

/**
 * How many twelfths of a broad screen each tile takes, where `units` small ones stand
 * side by side. It takes as few rows as it can, each about as full as the others, and a
 * row with room left is shared out over its tiles.
 */
export function twelfths(sizes: Size[], units: number): number[] {
  const want = sizes.map((s) => (s === "full" ? Math.min(units, 3) : s === "wide" ? 2 : 1));
  // For the first n tiles: the rows, how unevenly full they are, and where the last one begins.
  const best: { rows: number; gap: number; from: number }[] = [{ rows: 0, gap: 0, from: 0 }];
  for (let n = 1; n <= want.length; n++)
    for (let from = n - 1, sum = 0; from >= 0 && (sum += want[from]) <= units; from--) {
      const here = { rows: best[from].rows + 1, gap: best[from].gap + (units - sum) ** 2, from };
      if (!best[n] || here.rows < best[n].rows || (here.rows === best[n].rows && here.gap < best[n].gap)) best[n] = here;
    }
  const out: number[] = [];
  for (let n = want.length; n > 0; n = best[n].from) {
    const row = want.slice(best[n].from, n);
    let [sum, left] = [row.reduce((a, b) => a + b, 0), 12];
    out.unshift(
      ...row.map((w) => {
        const span = Math.round((left * w) / sum);
        sum -= w;
        left -= span;
        return span;
      }),
    );
  }
  return out;
}

/** The least a widget's position says about its width: `size_of` in engine/dashboards/forms.py. */
export const sizeOf = (w: number): Size => (w >= GRID_COLS ? "full" : w > GRID_COLS / 2 ? "wide" : "small");

/** Rows of `sizes` in a window that is `width` wide, in columns of 24 each. */
export function widths(sizes: Size[], width: number): number[] {
  const [per, all] = width >= BROAD ? [twelfths(sizes, 6), 12] : width >= FOUR ? [twelfths(sizes, 4), 12] : [sixths(sizes), 6];
  return per.map((n) => (n * GRID_COLS) / all);
}

/** The places in the grid of 24 columns that `sizes` get in a window that is `width` wide, each row as high as the highest in it. */
export function flowPlaces(sizes: Size[], heights: number[], width: number): Place[] {
  const spans = widths(sizes, width);
  const out: Place[] = [];
  let [x, y, first] = [1, 1, 0];
  spans.forEach((w, i) => {
    out.push({ x, y, w, h: heights[i] });
    x += w;
    if (x <= GRID_COLS && i < spans.length - 1) return;
    const h = Math.max(...heights.slice(first, i + 1));
    for (let j = first; j <= i; j++) out[j].h = h;
    [x, y, first] = [1, y + h, i + 1];
  });
  return out;
}
