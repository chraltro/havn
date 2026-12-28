import { analyzeColumns, pivotByColor, plotted, splitBy } from "./columns";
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
  | "dates"
  | "labels"
  | "labelPlace"
  | "labelFormat"
  | "lines"
  | "bands"
  | "low"
  | "high"
  | "target"
  | "columns";

const AXES: Setting[] = ["titles", "nulls", "palette", "limits", "hideX", "hideY", "grid"];
const OVER_PLACES: Setting[] = [...AXES, "legend", "dates", "labels", "labelPlace", "labelFormat", "lines", "bands"];
const without = (...some: Setting[]) => OVER_PLACES.filter((s) => !some.includes(s));

const USED: Record<ChartType, Setting[]> = {
  bar: OVER_PLACES,
  grouped: OVER_PLACES,
  line: OVER_PLACES,
  area: OVER_PLACES,
  combo: [...OVER_PLACES, "columns"],
  stacked: without("labelPlace"),
  stacked100: without("labelPlace", "limits"),
  stacked_area: without("labels", "labelPlace", "labelFormat"),
  scatter: without("legend"),
  bubble: [...AXES, "lines", "bands"],
  hbar: without("limits", "hideX", "hideY", "labels", "labelPlace", "labelFormat"),
  waterfall: [...AXES.filter((s) => s !== "palette"), "dates", "lines", "bands"],
  boxplot: [...AXES, "dates", "lines", "bands"],
  histogram: ["titles", "nulls", "palette", "hideX", "hideY", "grid"],
  pie: ["palette", "legend", "dates", "labels", "labelFormat"],
  donut: ["palette", "legend", "dates", "labels", "labelFormat"],
  treemap: ["palette", "dates"],
  funnel: ["palette", "dates"],
  heatmap: ["nulls", "palette"],
  sankey: ["palette"],
  radar: ["palette", "legend"],
  gauge: ["palette", "low", "high"],
  progress: ["palette", "dates", "target"],
  bullet: ["palette", "low", "high", "target"],
  sparkline: ["nulls", "palette"],
};

/** Whether setting it changes anything on a chart of this type. */
export const uses = (type: string, setting: Setting): boolean => (USED[type as ChartType] ?? OVER_PLACES).includes(setting);

/** Types with a colour per row, by the name in it. */
const BY_NAME = ["pie", "donut", "treemap", "funnel", "waterfall", "boxplot", "bubble", "radar", "sankey"];
/** Types that draw one of the numbers. */
const OF_ONE = ["gauge", "progress", "bullet", "histogram", "sparkline", "scatter", "heatmap"];

/** What can have a colour of its own: the names in the rows, or the columns and the values of a colour column. */
export function coloured(type: string, columns: string[], rows: Row[], encoding?: { x?: string; y?: string; color?: string } | null): string[] {
  const cols = analyzeColumns(columns, rows);
  const { x, y } = plotted(cols);
  const split = splitBy(type, columns, rows, encoding);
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
