import { analyzeColumns, numberIn, plotted, type ReadAs } from "./columns";
import type { Locale } from "./format";
import type { ChartConfig, Row } from "./types";
import { word } from "./words";

/*
 * How many names a chart of a widget's own rows shows, and what becomes of the
 * others. A saved answer comes from the server with that settled
 * (engine/dashboards/pictures.py); engine/report_charts.py does the same as
 * this for paper.
 */

/** What a piece called Other is made of: a name for each column of `rows`, which has a row per place along the axis. */
export interface Left {
  names: (string | null)[];
  rows: (number | null)[][];
  /** How many names there are besides. */
  more: number;
}

/** As many as there are. */
export const ALL_ROWS = 500;

/** Shares of a whole: what is not shown has to be somewhere. */
const WHOLE = ["pie", "donut", "treemap"];
/** A pie with nobody's choice of slices has one per month of a year. */
const SLICES = 12;
const STACKS = ["stacked", "stacked100", "stacked_area"];
/** Charts with a mark or a place per name. */
export const COUNTED = [...WHOLE, ...STACKS, "bar", "grouped", "hbar", "line", "area", "combo", "funnel", "radar"];

const size = (v: number | null) => Math.abs(v ?? 0);
const chosen = (v: unknown) => (typeof v === "number" && v > 0 ? v : null);

/** The places of the `most` largest of `sizes`, in the order they stand. */
const largest = (sizes: number[], most: number) =>
  sizes
    .map((v, i) => [v, i])
    .sort((a, b) => b[0] - a[0])
    .slice(0, most)
    .map(([, i]) => i)
    .sort((a, b) => a - b);

/** What there is to choose a number of: names with a mark or a colour each, and names along the axis beside them. */
export function counts(type: string, columns: string[], rows: Row[], split: boolean, readAs?: ReadAs): { names: number; along: number | null; split: boolean } | null {
  if (!COUNTED.includes(type) || !rows.length) return null;
  const cols = analyzeColumns(columns, rows, readAs);
  const x = split ? 0 : plotted(cols).x;
  const places = cols[x]?.isText ? rows.length : null;
  if (split) return { names: columns.length - 1, along: places, split };
  return places === null ? null : { names: places, along: null, split };
}

export interface Folded {
  columns: string[];
  rows: Row[];
  /** The word for the piece the others are added together in. */
  rest?: string;
  left?: Left | null;
}

/** The rows with only as many names as someone has chosen. `split`: every column after the first is a name. */
export function fold(type: string, columns: string[], rows: Row[], split: boolean, config: ChartConfig | null | undefined, locale: Locale): Folded {
  const places = chosen(config?.along);
  const most = chosen(config?.rows) ?? ((type === "pie" || type === "donut") && !split && rows.length > SLICES + 1 ? SLICES : null);
  if ((!most && !places) || !COUNTED.includes(type) || !rows.length) return { columns, rows };
  const other = word(locale, "other");
  const cols = analyzeColumns(columns, rows, config?.readAs);
  const found = split ? { x: 0, y: columns.slice(1).map((_, i) => i + 1) } : plotted(cols);
  const rest = config?.rest;
  let out: Folded = { columns, rows };

  if (split && most && found.y.length > most) {
    const kept = largest(found.y.map((c) => rows.reduce((t, r) => t + size(numberIn(r[c])), 0)), most).map((i) => found.y[i]);
    const gone = found.y.filter((c) => !kept.includes(c));
    const together = rest ? rest === "together" : STACKS.includes(type);
    const sums = rows.map((r) => (gone.some((c) => numberIn(r[c]) !== null) ? gone.reduce((t, c) => t + (numberIn(r[c]) ?? 0), 0) : null));
    out = {
      columns: [columns[0], ...kept.map((c) => columns[c]), ...(together ? [other] : [])],
      rows: rows.map((r, i) => [r[0], ...kept.map((c) => r[c]), ...(together ? [sums[i]] : [])]),
      ...(together ? { rest: other, left: listed(gone.map((c) => columns[c]), rows.map((r) => gone.map((c) => numberIn(r[c])))) } : {}),
    };
  }

  const along = split ? places : most;
  if (!along || !cols[found.x]?.isText || out.rows.length <= along) return out;
  const drawn = split ? out.columns.slice(1).map((_, i) => i + 1) : found.y;
  // The first number is what the names are held against each other by; of a split it is all of them.
  const by = split ? drawn : drawn.slice(0, 1);
  const kept = type === "funnel" ? out.rows.slice(0, along).map((_, i) => i) : largest(out.rows.map((r) => by.reduce((t, c) => t + size(numberIn(r[c])), 0)), along);
  const shown = kept.map((i) => out.rows[i]);
  if (split || type === "funnel" || !(rest ? rest === "together" : WHOLE.includes(type)))
    return { ...out, rows: shown, left: out.left && { ...out.left, rows: kept.map((i) => out.left!.rows[i]) } };
  const gone = out.rows.filter((_, i) => !kept.includes(i));
  const sum = columns.map((_, c) => (c === found.x ? other : drawn.includes(c) ? gone.reduce((t, r) => t + (numberIn(r[c]) ?? 0), 0) : null));
  return { columns, rows: [...shown, sum], rest: other, left: listed(gone.map((r) => (r[found.x] ?? null) as string | null), [gone.map((r) => numberIn(r[found.y[0]]))]) };
}

/** The names of the rest, the largest first. */
export function listed(names: (string | null)[], rows: (number | null)[][]): Left {
  const sizes = names.map((_, i) => rows.reduce((t, r) => t + size(r[i]), 0));
  const order = names.map((_, i) => i).sort((a, b) => sizes[b] - sizes[a]);
  return { names: order.map((i) => names[i]), rows: rows.map((r) => order.map((i) => r[i])), more: 0 };
}
