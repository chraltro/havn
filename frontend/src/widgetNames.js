import { pivotByColor, splitBy } from "./charts/columns";
import { counts, fold } from "./charts/fold";
import { coloured, standing } from "./charts/settings";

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
  const readAs = config._visual?.readAs;
  const split = pivotByColor(data.columns, data.rows, splitBy(chartType, data.columns, data.rows, config.columnEncoding, readAs));
  const [columns, rows] = split ? [split.columns, split.rows] : [data.columns, data.rows];
  const there = counts(chartType, columns, rows, !!split, readAs);
  if (!there || (there.names < 2 && !(there.along > 1))) return null;
  const now = fold(chartType, columns, rows, !!split, { ...config, readAs }, locale);
  const fewer = !!now.rest || (split ? now.columns.length < columns.length : now.rows.length < rows.length);
  return { total: there.names, along: there.along > 1 ? there.along : null, rest: fewer && chartType !== "funnel" ? (now.rest ? "together" : "out") : null };
}

/** The names that have a colour each in a chart, in the order they are given out. */
export function drawnNames({ chartType, config, data }) {
  if (!data?.columns?.length || !data.rows?.length) return [];
  const { columns, rows } = data;
  const readAs = config._visual?.readAs;
  if (data.tile) return coloured(chartType, columns, rows).filter((n) => n !== data.tile.rest).slice(0, 8);
  if (standing(chartType, columns, rows, config.columnEncoding, readAs)) return [];
  const split = pivotByColor(columns, rows, splitBy(chartType, columns, rows, config.columnEncoding, readAs));
  const now = fold(chartType, (split ?? data).columns, (split ?? data).rows, !!split, { ...config, readAs }, "en");
  return (split ? now.columns.slice(1) : coloured(chartType, now.columns, now.rows, config.columnEncoding, readAs)).filter((n) => n !== now.rest).slice(0, 8);
}

/** What the draft of a linked widget changes about which numbers it is drawn from, or null when that is as it was. */
export function draftOf({ widget, widgetType, chartType, config }) {
  const chart = widgetType === "chart" ? chartType : null;
  const saved = widget.config || {};
  const same = widgetType === widget.widget_type && chart === (widget.chart_type ?? null) && ["rows", "along", "rest", "split"].every((k) => (config[k] || null) === (saved[k] || null));
  return same ? null : { widget_type: widgetType, chart_type: chart, rows: config.rows || 0, along: config.along || 0, rest: config.rest || null, split: !!config.split };
}
