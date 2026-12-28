import { pivotByColor, splitBy } from "./charts/columns";
import { counts, fold } from "./charts/fold";

/**
 * How many names there are to choose a number of in the widget editor, and what becomes of those not shown.
 * `{ total, along, rest }`, or null for a widget that has nothing to choose.
 */
export function namesShown({ widgetType, chartType, config, data, locale = "en" }) {
  if (!data?.columns?.length) return null;
  if (data.tile) {
    const { counts: there, adds, rest } = data.tile;
    if (!there || there.names < 2) return null;
    const hidden = !!rest || (widgetType === "chart" && !!config.rows && config.rows < there.names) || config.rest === "out";
    return { total: there.names, along: there.along > 1 ? there.along : null, rest: widgetType === "chart" && adds && hidden ? (rest ? "together" : config.rest || "out") : null };
  }
  if (widgetType !== "chart" || !data.rows?.length) return null;
  const split = pivotByColor(data.columns, data.rows, splitBy(chartType, data.columns, data.rows, config.columnEncoding));
  const [columns, rows] = split ? [split.columns, split.rows] : [data.columns, data.rows];
  const there = counts(chartType, columns, rows, !!split);
  if (!there || (there.names < 2 && !(there.along > 1))) return null;
  const now = fold(chartType, columns, rows, !!split, config, locale);
  const fewer = !!now.rest || (split ? now.columns.length < columns.length : now.rows.length < rows.length);
  return { total: there.names, along: there.along > 1 ? there.along : null, rest: fewer && chartType !== "funnel" ? (now.rest ? "together" : "out") : null };
}

/** What the draft of a linked widget changes about which numbers it is drawn from, or null when that is as it was. */
export function draftOf({ widget, widgetType, chartType, config }) {
  const chart = widgetType === "chart" ? chartType : null;
  const saved = widget.config || {};
  const same = widgetType === widget.widget_type && chart === (widget.chart_type ?? null) && ["rows", "along", "rest", "split"].every((k) => (config[k] || null) === (saved[k] || null));
  return same ? null : { widget_type: widgetType, chart_type: chart, rows: config.rows || 0, along: config.along || 0, rest: config.rest || null, split: !!config.split };
}
