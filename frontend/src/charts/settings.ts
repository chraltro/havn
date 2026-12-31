import { analyzeColumns, pivotByColor, placeOf, plotted, splitBy, type ReadAs } from "./columns";
import type { ChartType, Row } from "./types";

/** What can be set on a chart, as the widget editor groups it. Title, background, text size and number format are for all of them. */
export type Setting =
  | "titles"
  | "nulls"
  | "palette"
  | "limits"
  | "hideX"
  | "hideY"
  | "grid"
  | "legend"
  | "legendPlace"
  | "labelSeries"
  | "dates"
  | "labels"
  | "labelPlace"
  | "labelFormat"
  | "lines"
  | "bands"
  | "low"
  | "high"
  | "target"
  | "columns"
  | "right"
  | "log"
  | "axisFormat"
  | "totals"
  | "angle"
  | "map"
  | "through";

const AXES: Setting[] = ["titles", "nulls", "palette", "limits", "hideX", "hideY", "grid"];
const OVER_PLACES: Setting[] = [...AXES, "legend", "legendPlace", "labelSeries", "dates", "labels", "labelPlace", "labelFormat", "lines", "bands", "log", "axisFormat", "angle"];
const without = (...some: Setting[]) => OVER_PLACES.filter((s) => !some.includes(s));

const USED: Record<ChartType, Setting[]> = {
  bar: OVER_PLACES,
  grouped: OVER_PLACES,
  line: [...OVER_PLACES, "right"],
  area: OVER_PLACES,
  combo: [...OVER_PLACES, "columns", "right"],
  stacked: [...without("labelPlace", "log"), "totals"],
  stacked100: without("labelPlace", "limits", "log", "axisFormat"),
  stacked_area: without("labels", "labelPlace", "labelFormat", "labelSeries", "log"),
  scatter: [...without("legend", "legendPlace"), "through"],
  bubble: [...AXES, "lines", "bands", "log", "through"],
  hbar: without("limits", "hideX", "hideY", "labelPlace", "labelFormat", "labelSeries", "log", "angle"),
  waterfall: [...AXES, "dates", "lines", "bands", "axisFormat", "angle"],
  boxplot: [...AXES, "dates", "lines", "bands", "axisFormat", "log", "angle"],
  histogram: ["titles", "nulls", "palette", "hideX", "hideY", "grid", "angle"],
  pie: ["palette", "legend", "legendPlace", "dates", "labels", "labelFormat"],
  donut: ["palette", "legend", "legendPlace", "dates", "labels", "labelFormat"],
  treemap: ["palette", "dates"],
  map: ["nulls", "palette", "labels", "map", "through"],
  funnel: ["palette", "dates"],
  heatmap: ["nulls", "palette"],
  sankey: ["palette"],
  radar: ["palette", "legend", "legendPlace"],
  gauge: ["palette", "low", "high"],
  progress: ["palette", "dates", "target"],
  bullet: ["palette", "low", "high", "target"],
  sparkline: ["nulls", "palette"],
};

/** Whether setting it changes anything on a chart of this type. */
export const uses = (type: string, setting: Setting): boolean => (USED[type as ChartType] ?? OVER_PLACES).includes(setting);

/** What the box at a mark of this type can say besides its number: other columns, how much of the whole it is, and what a stack comes to. */
export const boxSays = (type: string, what: "columns" | "share" | "total"): boolean =>
  ({
    columns: ["bar", "grouped", "hbar", "line", "area", "stacked", "stacked100", "stacked_area", "combo", "waterfall", "pie", "donut", "treemap", "funnel", "sparkline"],
    share: ["bar", "hbar", "stacked", "stacked_area", "pie", "donut", "treemap", "funnel", "map"],
    total: ["stacked", "stacked_area"],
  })[what].includes(type);

/** What a column can be chosen for on a chart of this type. The others find their columns by what is in them. */
export function rolesOf(type: string): string[] {
  if (type === "bubble") return ["x", "y", "size"];
  if (["bar", "grouped", "hbar", "line", "area", "stacked", "stacked100", "stacked_area"].includes(type)) return ["x", "y", "color"];
  if (type === "combo") return ["x"];
  return ["scatter", "waterfall", "pie", "donut", "treemap", "funnel", "map"].includes(type) ? ["x", "y"] : [];
}

/** The names along the axis of columns that have one number each: one colour for all of them, and another for the ones that stand out. */
export function standing(type: string, columns: string[], rows: Row[], encoding?: { x?: string; y?: string; color?: string } | null, readAs?: ReadAs): { series: string; names: string[] } | null {
  if (!["bar", "grouped", "hbar"].includes(type) || splitBy(type, columns, rows, encoding, readAs)) return null;
  const cols = analyzeColumns(columns, rows, readAs);
  const found = plotted(cols);
  const x = encoding?.x ? placeOf(columns, encoding.x) : found.x;
  const y = encoding?.y ? [placeOf(columns, encoding.y)] : found.y;
  if (y.length !== 1 || y[0] < 0 || x < 0 || !cols[x]?.isText) return null;
  return { series: columns[y[0]], names: [...new Set(rows.map((r) => r[x]).filter((v) => v !== null && v !== undefined && v !== "").map(String))] };
}

/** Whether each mark of the chart has one number of its own, and with it a colour that can follow the number. */
export function oneEach(...of: Parameters<typeof coloured>): boolean {
  const [type] = of;
  if (["pie", "donut", "treemap", "funnel", "heatmap", "map"].includes(type)) return true;
  return ["bar", "grouped", "hbar"].includes(type) && !splitBy(...of) && (!!standing(...of) || coloured(...of).length === 1);
}

/** Types with a colour per row, by the name in it. */
const BY_NAME = ["pie", "donut", "treemap", "funnel", "waterfall", "boxplot", "bubble", "radar", "sankey"];
/** Types that draw one of the numbers. */
const OF_ONE = ["gauge", "progress", "bullet", "histogram", "sparkline", "scatter", "heatmap", "map"];

/** What can have a colour of its own: the names in the rows, or the columns and the values of a colour column. */
export function coloured(type: string, columns: string[], rows: Row[], encoding?: { x?: string; y?: string; color?: string } | null, readAs?: ReadAs): string[] {
  const cols = analyzeColumns(columns, rows, readAs);
  const { x, y } = plotted(cols);
  const split = splitBy(type, columns, rows, encoding, readAs);
  if (BY_NAME.includes(type) || (type === "hbar" && y.length === 1 && !split)) {
    const from = cols.filter((c) => c.isText && (c.index === x || !cols[x].isTemporal)).slice(0, 1);
    return [...new Set(from.flatMap((c) => rows.map((r) => r[c.index])).filter((v) => v !== null && v !== undefined && v !== "").map(String))];
  }
  if (OF_ONE.includes(type)) {
    const numeric = cols.filter((c) => c.isNumeric).map((c) => c.index);
    const drawn = type === "scatter" ? y[0] : type === "sparkline" && numeric.includes(1) ? 1 : numeric[0];
    return drawn === undefined ? [] : [columns[drawn]];
  }
  return pivotByColor(columns, rows, split)?.columns.slice(1) ?? y.map((i) => columns[i]);
}
