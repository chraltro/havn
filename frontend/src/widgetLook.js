import { coloured, uses } from "./charts/settings";
import { ownColor } from "./charts/style";

/** The settings of how a chart looks, by what the widget editor calls them. */
const LOOK = {
  textSize: null,
  showGridlines: "grid", gridlineStyle: "grid", gridlineColor: "grid",
  hideXLabels: "hideX", hideYLabels: "hideY", showLegend: "legend", dateFormat: "dates",
  showDataLabels: "labels", dataLabelPosition: "labelPlace", dataLabelFormat: "labelFormat",
  legendPosition: "legendPlace",
};
const NUMBERS = { chart: ["numberFormat", "decimalPrecision", "displayUnits", "currency"], kpi: ["kpiValueFormat", "kpiDecimals", "displayUnits", "currency"] };

/** The names a chart gives a colour, in their order. */
const namesIn = (widget, data) =>
  data?.columns?.length ? coloured(widget.chart_type, data.columns, data.rows || [], widget.config?.columnEncoding) : [];

/** The colours of a chart, for another with the same names or with its own. */
function colors(from, data) {
  const own = from.config?.seriesColors || {};
  if (!Object.keys(own).length) return { palette: from.config?.palette, seriesColors: undefined };
  const inOrder = namesIn(from, data).map((name) => ownColor(from.config, name)).filter(Boolean);
  // One with other names takes the same colours in the same order.
  return { palette: [...new Set(inOrder.length ? inOrder : Object.values(own))], seriesColors: own };
}

/** `to`'s settings with the look of `from`. What `to` shows, its title, axis limits, lines and clicks stay its own. */
export function withLook(to, from, { data, numbers = false } = {}) {
  const config = { ...to.config };
  const set = (key, value) => { if (value === undefined || value === null) delete config[key]; else config[key] = value; };
  set("bgColor", from.config?.bgColor);
  if (from.widget_type === "chart" && to.widget_type === "chart") {
    const both = (setting) => !setting || (uses(from.chart_type, setting) && uses(to.chart_type, setting));
    for (const [key, setting] of Object.entries(LOOK)) if (both(setting)) set(key, from.config?.[key]);
    for (const [key, value] of Object.entries(colors(from, data))) set(key, value);
  }
  if (from.widget_type === "kpi" && to.widget_type === "kpi") for (const key of ["textSize", "kpiAlign", "kpiColor"]) set(key, from.config?.[key]);
  if (numbers && from.widget_type === to.widget_type) for (const key of NUMBERS[to.widget_type] || []) set(key, from.config?.[key]);
  return config;
}

/** What there is to copy to: everything with a surface of its own. */
export const canTakeLook = (widget) => widget.widget_type !== "divider";
