import React, { useMemo } from "react";
import Kpi from "./charts/Kpi";
import Note from "./charts/Note";
import { displayNames, withoutNulls } from "./charts/SavedChart";
import WidgetChart from "./charts/WidgetChart";
import SortableTable from "./SortableTable";
import { plainName } from "./plainName";

/*
 * What a widget shows, the same on the canvas, on a published page and in the
 * preview of its editor.
 */

/** What each column is called for somebody who reads: the name it was given, else readable words. */
export const headings = (columns, config) => displayNames(columns, config).map(plainName);

/** Widgets that show what they are given and have no query. */
export const isStill = (widget) => ["text", "image", "divider"].includes(widget.widget_type);

/** A line, and a note or a picture that was asked to, stand on the page itself, without a box around them. */
export const standsBare = (widget) => widget.widget_type === "divider" || (isStill(widget) && !!widget.config?.plain);

function Still({ widget }) {
  const config = widget.config || {};
  if (widget.widget_type === "divider") return <hr style={{ border: "none", borderTop: "1px solid var(--havn-border)", margin: "auto 0", width: "100%" }} />;
  if (widget.widget_type === "image") {
    if (!config.image_url) return <div style={st.missing}>No picture chosen</div>;
    return <img className="hv-image" src={config.image_url} alt={widget.title || ""} style={{ objectFit: config.fit }} />;
  }
  // Older notes keep their text where a query would be.
  const text = config.content || widget.sql_query;
  return text ? <div style={st.text}><Note text={text} look={config} /></div> : <div style={st.missing}>Nothing written yet</div>;
}

/**
 * The result of a widget, drawn. `onPick` is called with the column and the
 * cell of a mark that was clicked, as the query returned them.
 */
export default function WidgetContent({ widget, data, onPick }) {
  return isStill(widget) ? <Still widget={widget} /> : <Result widget={widget} data={data} onPick={onPick} />;
}

function Result({ widget, data, onPick }) {
  const { widget_type: type, chart_type: form } = widget;
  const saved = widget.config || {};
  // The project's own currency, for an amount that does not say another.
  const config = useMemo(() => (saved.currency || !data.currency ? saved : { ...saved, currency: data.currency }), [saved, data.currency]);
  const rows = useMemo(() => withoutNulls(data.rows, config.nullHandling), [data.rows, config.nullHandling]);
  if (type === "kpi") return <Kpi columns={data.columns} rows={data.rows} config={config} unit={data.tile?.unit} />;
  if (type === "chart") {
    const { series, labels, grain, rest, unit, usual } = data.tile ?? {};
    return (
      <div style={st.chart}>
        <WidgetChart type={form} data={{ columns: data.columns, rows: data.rows, series, labels, grain, rest, left: data.tile?.left, adds: data.tile?.adds, whole: data.tile?.whole, sums: data.adds, unit, usual }} config={config} name={widget.title || data.tile?.title || ""} fill onPick={onPick} />
      </div>
    );
  }
  return (
    <SortableTable
      fill
      report
      columns={data.columns}
      labels={headings(data.columns, config)}
      columnTypes={data.column_types}
      hiddenColumns={data.masked}
      rows={rows}
      conditionalRules={config.conditionalRules}
      showSummary={config.showSummary}
      columnFormats={config.columnFormats}
      currency={config.currency}
      truncated={data.truncated}
      countBelow
    />
  );
}

const st = {
  chart: { flex: 1, minHeight: 0, display: "flex", flexDirection: "column", padding: "10px 14px 8px" },
  text: { padding: 12, fontSize: 14, color: "var(--havn-text)", overflow: "auto", flex: 1 },
  missing: { display: "flex", alignItems: "center", justifyContent: "center", flex: 1, opacity: 0.4, fontSize: 13 },
};
