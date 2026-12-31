/*
 * A widget shows the rows of its own SQL, or a saved answer or a metric that
 * `source_ref` names. The server runs both; only the first has `sql_query`.
 */

import { $locale } from "./words";
import { CHART_TYPES } from "./charts/types";
import { periodText, spanText } from "./charts/format";
import { pressedText } from "./filters/words";

/** True for a widget that shows a saved answer or a metric instead of its own SQL. */
export const isLinked = (widget) => !!widget?.source && widget.source !== "sql";

/** True when the server has something to run for the widget. Notes keep their text in `sql_query`. */
export const hasQuery = (widget) =>
  !["text", "image", "divider"].includes(widget?.widget_type) && (isLinked(widget) || !!widget?.sql_query);

const KINDS = { text: "Note", image: "Picture", divider: "Line", kpi: "Key figure", table: "Table", filter: "Filter" };

/** What a widget is called where it is one of several: its title, the title of what it shows, or its kind. */
export function widgetName(widget, shownTitle) {
  if (widget.title || shownTitle) return widget.title || shownTitle;
  if (widget.widget_type !== "chart") return KINDS[widget.widget_type] || "Widget";
  const label = CHART_TYPES.find((t) => t.id === widget.chart_type)?.label;
  return label ? `${label} chart` : "Chart";
}

// The chart types drawn for each form of an answer, the usual one first, as in engine/dashboards/forms.py.
const CHARTS = {
  line: ["line", "area", "sparkline"],
  lines: ["line", "area"],
  column: ["bar", "waterfall"],
  combo: ["combo"],
  stacked: ["stacked", "stacked_area"],
  grouped: ["grouped", "heatmap"],
  stacked100: ["stacked100"],
  bars: ["hbar", "bar", "line", "area", "waterfall", "treemap", "funnel", "map"],
  pie: ["pie", "donut"],
};

function storedAs(widget, form) {
  if (form === "figure") return ["kpi", null];
  if (form === "table") return ["table", null];
  if (!CHARTS[form]) return [widget.widget_type, widget.chart_type];
  return ["chart", CHARTS[form].includes(widget.chart_type) ? widget.chart_type : CHARTS[form][0]];
}

/**
 * The dates a figure with no time axis is added up over, such as revenue per
 * city: "December 2025 to November 2026", and "March 2026" when that month was
 * pressed. The chart itself does not show them.
 */
export function datesOf(tile, locale = $locale(), data = null) {
  // Its axis, or its first column, has the dates already.
  if (data?.rows?.length > 1 && /^(DATE|TIMESTAMP)/i.test(data.column_types?.[0] ?? "")) return null;
  if (!tile?.in_period || tile.grain || !tile.from || !tile.to) return null;
  return spanText(locale, tile.from, tile.to);
}

/** The widget with its dates under a single number, which has room for them, or with the dates to write after its name. */
export function dated(widget, tile, data, locale = $locale()) {
  const dates = datesOf(tile, locale, data);
  if (!dates || widget.widget_type !== "kpi" || widget.config?.kpiSubtitle) return { widget, dates };
  return { widget: { ...widget, config: { ...widget.config, kpiSubtitle: dates } }, dates: null };
}

// One series looks the same in these as in the plain chart, so nobody needs telling.
const ALIKE = ["stacked", "stacked_area", "grouped", "combo"];

/** What to say when the chart someone picked is not the one the numbers can be drawn as; null when it is. */
export function drawnInstead(widget, tile) {
  if (!isLinked(widget) || widget.widget_type !== "chart" || !tile?.widget_type) return null;
  if (tile.widget_type === "chart" && tile.chart_type === widget.chart_type) return null;
  if (["bar", "area"].includes(tile.chart_type) && ALIKE.includes(widget.chart_type)) return null;
  const name = (id) => CHART_TYPES.find((c) => c.id === id)?.label.toLowerCase() || id;
  const a = (words) => `${/^[aeiou]/.test(words) ? "an" : "a"} ${words} chart`;
  const drawn = { hbar: "horizontal bars", bar: "columns", line: "a line", area: "an area" }[tile.chart_type];
  const instead = tile.widget_type === "kpi" ? "a figure" : tile.widget_type === "table" ? "a table" : drawn || a(name(tile.chart_type));
  return `These numbers do not fit ${a(name(widget.chart_type))}, so they are shown as ${instead}.`;
}

/** The widget with what the server says about its answer: title, form, column names and unit. */
export function describedBy(widget, tile, failed = false) {
  if (!isLinked(widget)) return widget;
  // Its name comes with its figures.
  if (!tile) return widget.title ? widget : { ...widget, title: failed ? widget.source_ref || "" : "…" };
  // The server says which chart it is, for this view and the simple one.
  const [widgetType, chartType] = tile.widget_type ? [tile.widget_type, tile.chart_type ?? null] : storedAs(widget, tile.form);
  const config = widget.config || {};
  const names = { previous_period: "previous period", ...tile.labels, ...config._visual?.columnDisplayNames };
  return {
    ...widget,
    title: widget.title || tile.title || widget.source_ref || "",
    widget_type: widgetType,
    chart_type: chartType,
    config: {
      ...(tile.unit ? { suffix: ` ${tile.unit}` } : {}),
      ...config,
      _visual: { ...config._visual, columnDisplayNames: names },
    },
  };
}

/** What the database said went wrong, without the piece of SQL it points at. */
export const plainError = (error) => String(error ?? "").replace(/\s*\n\s*LINE \d+:[\s\S]*$/, "");

/** What was pressed in a chart, to read: "March 2026" for the month that is stored as 2026-03-01 00:00:00. */
export function pickedText(column, value) {
  const text = String(value);
  if (!/^\d{4}-\d{2}-\d{2}([ T]00:00(:00(\.0+)?)?)?$/.test(text)) return pressedText($locale(), value);
  return periodText($locale(), text, /(?:^|_)(year|quarter|month|week|day)$/i.exec(column)?.[1].toLowerCase());
}
