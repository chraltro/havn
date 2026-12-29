import { pickedText } from "./widgetSource";

export const MAX_STEPS = 5;

/** What a click in a chart opens, step by step, as its maker chose it. */
export function drillSteps(widget) {
  const by = widget?.config?.drill_down?.by;
  return widget?.config?.drill_down?.enabled && Array.isArray(by) ? by.slice(0, MAX_STEPS) : [];
}

const LINES = ["line", "area", "sparkline"];
/** More names than fit under columns read better beside bars. */
const MANY = 12;

/** The widget as it draws one of its steps. `about` is what the server says of it. */
export function openedWidget(widget, about, rows) {
  if (!about) return widget;
  if (about.rows) return { ...widget, widget_type: "table", config: { ...widget.config, conditionalRules: undefined, showSummary: undefined } };
  let form = widget.chart_type;
  if (!about.timed) {
    if (LINES.includes(form)) form = "bar";
    else if (form === "stacked_area") form = "stacked";
    // Nothing runs from one name to the next.
    else if (form === "combo") form = "grouped";
    if (form === "bar" && rows > MANY) form = "hbar";
  }
  const encoding = widget.config?.encoding;
  const moved = encoding && Object.fromEntries(Object.entries(encoding).map(([k, v]) => [k, v === about.from ? about.to : v]));
  return { ...widget, chart_type: form, config: { ...widget.config, ...(moved && { encoding: moved }) } };
}

/** One pressed mark, as the path over the chart says it. */
export const stepText = ({ column, value }) => (value === null || value === "" ? "(empty)" : pickedText(column, value));
